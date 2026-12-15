from collections.abc import Mapping
from datetime import date

from rest_framework import serializers as s

from .models import OrderLine, Payment, SalesOrder
from .order_queries import BIGINT_MAX, INT_MAX, MONEY_MAX


class StrictInput(s.Serializer):
    def to_internal_value(self, data):
        if isinstance(data, Mapping):
            unknown = data.keys() - self.fields.keys()
            if unknown:
                raise s.ValidationError({key: "Неизвестное поле." for key in sorted(unknown)})
        return super().to_internal_value(data)


class Integer(s.IntegerField):
    def to_internal_value(self, data):
        if type(data) is not int:
            self.fail("invalid")
        return super().to_internal_value(data)


class Pin(s.RegexField):
    def to_internal_value(self, data):
        if not isinstance(data, str):
            self.fail("invalid")
        return super().to_internal_value(data)


class LoginInput(StrictInput):
    pin = Pin(r"^[0-9]{4}$", trim_whitespace=False, min_length=4, max_length=4, write_only=True,
              style={"input_type": "password"})
    module = s.ChoiceField(choices=("POS", "Waiter", "Kitchen", "Office"))


class OpenTableInput(StrictInput):
    channel = s.ChoiceField(choices=SalesOrder.Channel.choices, required=False)
    table_id = Integer(min_value=1, max_value=BIGINT_MAX, required=False)
    responsible_id = Integer(min_value=1, max_value=BIGINT_MAX, required=False)

    def validate(self, attrs):
        if attrs.get("channel") == SalesOrder.Channel.TAKEAWAY:
            forbidden = attrs.keys() & {"table_id", "responsible_id"}
            if forbidden:
                raise s.ValidationError({field: "Поле недоступно для заказа навынос." for field in sorted(forbidden)})
        else:
            if "table_id" not in attrs:
                raise s.ValidationError({"table_id": "Укажите стол."})
            # Keep the canonical request of existing dine-in commands.
            attrs.pop("channel", None)
        return attrs


class OrderListInput(StrictInput):
    channel = s.ChoiceField(choices=SalesOrder.Channel.choices, required=False)


class VersionInput(StrictInput):
    version = Integer(min_value=1, max_value=BIGINT_MAX, help_text="Ожидаемая версия открытого заказа.")


class DeleteVersionInput(StrictInput):
    version = s.RegexField(r"^[1-9][0-9]{0,18}\Z", trim_whitespace=False)

    def validate_version(self, value):
        return Integer(min_value=1, max_value=BIGINT_MAX).run_validation(int(value))


class ModifierInput(StrictInput):
    id = Integer(min_value=1, max_value=BIGINT_MAX)
    quantity = Integer(min_value=1, max_value=32767)


class AddLineInput(VersionInput):
    variant_id = Integer(min_value=1, max_value=BIGINT_MAX)
    expected_unit_minor = Integer(min_value=0, max_value=MONEY_MAX, required=False,
                                  help_text="Ожидаемая цена единицы с выбранными модификаторами.")
    guest_no = Integer(min_value=1, max_value=INT_MAX, default=1, allow_null=True,
                       help_text="Номер гостя. null обозначает общее блюдо.")
    quantity = Integer(min_value=1, max_value=INT_MAX)
    course_no = Integer(min_value=0, max_value=3, default=0)
    comment = s.CharField(max_length=500, default="", allow_blank=True, trim_whitespace=False)
    modifiers = ModifierInput(many=True, default=list)

    def validate_modifiers(self, modifiers):
        return unique_modifiers(modifiers)


def unique_modifiers(modifiers):
    if len({modifier["id"] for modifier in modifiers}) != len(modifiers):
        raise s.ValidationError("Каждый модификатор указывается один раз.")
    return sorted(modifiers, key=lambda modifier: modifier["id"])


class EditLineInput(VersionInput):
    variant_id = Integer(min_value=1, max_value=BIGINT_MAX, required=False)
    expected_unit_minor = Integer(min_value=0, max_value=MONEY_MAX, required=False,
                                  help_text="Ожидаемая цена единицы с выбранными модификаторами.")
    guest_no = Integer(min_value=1, max_value=INT_MAX, required=False, allow_null=True)
    quantity = Integer(min_value=0, max_value=INT_MAX, required=False)
    course_no = Integer(min_value=0, max_value=3, required=False)
    comment = s.CharField(max_length=500, required=False, allow_blank=True, trim_whitespace=False)
    modifiers = ModifierInput(many=True, required=False)

    def validate_modifiers(self, modifiers):
        return unique_modifiers(modifiers)

    def validate(self, attrs):
        if not attrs.keys() - {"version", "expected_unit_minor"} or (attrs.get("quantity") == 0 and len(attrs) != 2):
            raise s.ValidationError("Укажите изменения. Нулевое количество передаётся отдельно для отмены строки.")
        return attrs


class OptionalReasonInput(VersionInput):
    reason = s.CharField(max_length=500, required=False)


class ReasonInput(VersionInput):
    reason = s.CharField(max_length=500)


class DiscountInput(ReasonInput):
    discount_bp = Integer(min_value=0, max_value=10000)


class ReplacementInput(AddLineInput):
    guest_no = Integer(min_value=1, max_value=INT_MAX, required=False, allow_null=True)
    reason = s.CharField(max_length=500)


class MoveOrderInput(VersionInput):
    table_id = Integer(min_value=1, max_value=BIGINT_MAX)


class ResponsibleInput(VersionInput):
    responsible_id = Integer(min_value=1, max_value=BIGINT_MAX)


class SendBatchInput(VersionInput):
    line_nos = s.ListField(child=Integer(min_value=1, max_value=INT_MAX), allow_empty=False)

    def validate_line_nos(self, numbers):
        if len(set(numbers)) != len(numbers):
            raise s.ValidationError("Номера строк должны быть уникальны.")
        return sorted(numbers)


class BatchReadyInput(SendBatchInput):
    def to_internal_value(self, data):
        if isinstance(data, Mapping) and data.keys() - self.fields.keys():
            raise s.ValidationError({"detail": "Допустимы только version и line_nos."})
        return super().to_internal_value(data)


class ServeInput(VersionInput):
    target_state = s.ChoiceField(choices=[OrderLine.State.SERVED, OrderLine.State.READY],
                                 help_text="SERVED — подача, READY — исправление до расчёта.")


class PaymentInput(VersionInput):
    expected_total_minor = Integer(min_value=0, max_value=MONEY_MAX)
    method = s.ChoiceField(choices=Payment.Method.choices, allow_null=True,
                           help_text="null для закрытия заказа с нулевым итогом.")
    cash_minor = Integer(min_value=0, max_value=MONEY_MAX)
    card_minor = Integer(min_value=0, max_value=MONEY_MAX)
    cash_received_minor = Integer(min_value=0, max_value=MONEY_MAX)


class ErrorResponse(s.Serializer):
    code = s.CharField()
    detail = s.CharField()
    fields = s.DictField(child=s.JSONField(), required=False)


class CsrfResponse(s.Serializer):
    csrf_token = s.CharField()


class EmployeeResponse(s.Serializer):
    id = s.IntegerField()
    display_name = s.CharField()
    role = s.ChoiceField(choices=("WAITER", "COOK", "ADMIN"))
    module = s.ChoiceField(choices=("POS", "Waiter", "Kitchen", "Office"))


class CommandResponse(s.Serializer):
    order_id = s.IntegerField()
    version = s.IntegerField()


class OpenResponse(CommandResponse):
    guest_no = s.IntegerField()
    responsible_id = s.IntegerField(allow_null=True)


class GuestCommandResponse(CommandResponse):
    guest_no = s.IntegerField()


class AddLineResponse(CommandResponse):
    line_no = s.IntegerField()


class TransitionResponse(AddLineResponse):
    state = s.ChoiceField(choices=OrderLine.State.choices)


class EditLineResponse(TransitionResponse):
    guest_no = s.IntegerField(allow_null=True)
    quantity = s.IntegerField()
    variant_id = s.IntegerField()
    course_no = s.IntegerField()
    comment = s.CharField()


class OrderStateResponse(CommandResponse):
    state = s.ChoiceField(choices=SalesOrder.State.choices)


class DeleteLineResponse(TransitionResponse):
    order_state = s.ChoiceField(choices=SalesOrder.State.choices)


class DiscountResponse(CommandResponse):
    discount_bp = s.IntegerField()


class MoveOrderResponse(CommandResponse):
    table_id = s.IntegerField()


class ResponsibleResponse(CommandResponse):
    responsible_id = s.IntegerField()
    responsible_name = s.CharField()


class BatchResponse(CommandResponse):
    batch_no = s.IntegerField()
    line_nos = s.ListField(child=s.IntegerField())


class CourseResponse(CommandResponse):
    course_no = s.IntegerField()
    line_nos = s.ListField(child=s.IntegerField())


class BillCommandResponse(CommandResponse):
    total_minor = s.IntegerField()


class TableOrderResponse(s.Serializer):
    id = s.IntegerField()
    version = s.IntegerField()
    responsible_id = s.IntegerField()
    responsible_name = s.CharField()
    guest_count = s.IntegerField()
    total_minor = s.IntegerField()
    first_sent_at = s.DateTimeField(allow_null=True)


class FloorResponse(s.Serializer):
    id = s.IntegerField()
    label = s.CharField()
    grid_col = s.IntegerField()
    grid_row = s.IntegerField()
    status = s.ChoiceField(choices=("FREE", "TAKING_ORDER", "SENT", "BILL_REQUESTED"))
    order = TableOrderResponse(allow_null=True)


class KitchenOption(s.Serializer):
    id = s.IntegerField()
    name = s.CharField()
    max_quantity = s.IntegerField()
    is_available = s.BooleanField()


class MenuOption(KitchenOption):
    extra_minor = s.IntegerField()


class KitchenGroup(s.Serializer):
    id = s.IntegerField()
    name = s.CharField()
    min_choices = s.IntegerField()
    max_choices = s.IntegerField()
    options = KitchenOption(many=True)


class MenuGroup(KitchenGroup):
    options = MenuOption(many=True)


class KitchenVariant(s.Serializer):
    is_orderable = s.BooleanField()
    id = s.IntegerField()
    name = s.CharField()
    is_available = s.BooleanField()
    modifier_groups = KitchenGroup(many=True)


class MenuVariant(KitchenVariant):
    price_minor = s.IntegerField()
    modifier_groups = MenuGroup(many=True)


class KitchenItem(s.Serializer):
    is_orderable = s.BooleanField()
    id = s.IntegerField()
    name = s.CharField()
    is_available = s.BooleanField()
    variants = KitchenVariant(many=True)


class MenuItem(KitchenItem):
    variants = MenuVariant(many=True)


class KitchenCategory(s.Serializer):
    id = s.IntegerField()
    name = s.CharField()
    sort_order = s.IntegerField()
    items = KitchenItem(many=True)


class MenuCategory(KitchenCategory):
    items = MenuItem(many=True)


class KitchenLineModifier(s.Serializer):
    modifier_id = s.IntegerField()
    group_name = s.CharField()
    modifier_name = s.CharField()
    quantity = s.IntegerField()


class OrderLineModifier(KitchenLineModifier):
    extra_minor = s.IntegerField()


class KitchenLine(s.Serializer):
    line_no = s.IntegerField()
    item_name = s.CharField()
    variant_name = s.CharField()
    quantity = s.IntegerField()
    state = s.ChoiceField(choices=OrderLine.State.choices)
    batch_no = s.IntegerField(allow_null=True)
    course_no = s.IntegerField()
    comment = s.CharField(allow_blank=True)
    course_released_at = s.DateTimeField(allow_null=True)
    sent_at = s.DateTimeField(allow_null=True)
    timer_minutes = s.IntegerField(allow_null=True)
    modifiers = KitchenLineModifier(many=True)


class OrderLineResponse(KitchenLine):
    variant_id = s.IntegerField(help_text="ID выбранного варианта, сохраняется после архивации.")
    guest_no = s.IntegerField(allow_null=True)
    base_price_minor = s.IntegerField()
    line_total_minor = s.IntegerField()
    modifiers = OrderLineModifier(many=True)


class OrderSummary(s.Serializer):
    id = s.IntegerField()
    channel = s.ChoiceField(choices=SalesOrder.Channel.choices)
    table_id = s.IntegerField(allow_null=True)
    created_by_id = s.IntegerField()
    responsible_id = s.IntegerField(allow_null=True)
    responsible_name = s.CharField(allow_null=True)
    state = s.ChoiceField(choices=SalesOrder.State.choices)
    version = s.IntegerField()


class OrderSection(s.Serializer):
    guest_no = s.IntegerField(allow_null=True)
    subtotal_minor = s.IntegerField()


class OrderResponse(OrderSummary):
    bill_requested_at = s.DateTimeField(allow_null=True)
    subtotal_minor = s.IntegerField()
    discount_bp = s.IntegerField()
    total_minor = s.IntegerField()
    guests = s.ListField(child=s.IntegerField())
    lines = OrderLineResponse(many=True)
    sections = OrderSection(many=True)


class KitchenBatchResponse(s.Serializer):
    order_id = s.IntegerField()
    batch_no = s.IntegerField()
    version = s.IntegerField()
    table_label = s.CharField(allow_null=True)
    channel = s.ChoiceField(choices=SalesOrder.Channel.choices)
    responsible_name = s.CharField(allow_null=True)
    sent_at = s.DateTimeField()
    lines = KitchenLine(many=True)


class BillModifier(s.Serializer):
    group_name = s.CharField()
    modifier_name = s.CharField()
    quantity = s.IntegerField()
    extra_minor = s.IntegerField()


class BillLine(s.Serializer):
    item_name = s.CharField()
    variant_name = s.CharField()
    quantity = s.IntegerField()
    base_price_minor = s.IntegerField()
    line_total_minor = s.IntegerField()
    modifiers = BillModifier(many=True)


class BillSection(s.Serializer):
    guest_no = s.IntegerField(allow_null=True)
    subtotal_minor = s.IntegerField()
    lines = BillLine(many=True)


class BillResponse(s.Serializer):
    order_id = s.IntegerField()
    version = s.IntegerField()
    responsible_name = s.CharField(allow_null=True)
    sections = BillSection(many=True)
    subtotal_minor = s.IntegerField()
    discount_bp = s.IntegerField()
    total_minor = s.IntegerField()


class RecordedPayment(s.Serializer):
    method = s.ChoiceField(choices=Payment.Method.choices)
    cash_minor = s.IntegerField()
    card_minor = s.IntegerField()
    cash_received_minor = s.IntegerField()
    change_minor = s.IntegerField()
    paid_at = s.DateTimeField()


class SaleResponse(BillResponse):
    closed_at = s.DateTimeField()
    payment = RecordedPayment(allow_null=True)


class CloseResponse(BillCommandResponse):
    change_minor = s.IntegerField()
    state = s.ChoiceField(choices=[SalesOrder.State.CLOSED])
    sale = SaleResponse()


class CategoryFields(StrictInput):
    name = s.CharField(max_length=100)
    sort_order = Integer(min_value=0, max_value=INT_MAX)


class VariantFields(StrictInput):
    name = s.CharField(max_length=100)
    price_minor = Integer(min_value=0, max_value=MONEY_MAX)


class ItemFields(StrictInput):
    name = s.CharField(max_length=160)
    category_id = Integer(min_value=1, max_value=BIGINT_MAX)


class ItemCreate(ItemFields):
    variant = VariantFields()


class VariantCreate(VariantFields):
    item_id = Integer(min_value=1, max_value=BIGINT_MAX)


class OptionFields(StrictInput):
    name = s.CharField(max_length=100)
    extra_minor = Integer(min_value=0, max_value=MONEY_MAX)
    max_quantity = Integer(min_value=1, max_value=32767)


class OptionCreate(OptionFields):
    group_id = Integer(min_value=1, max_value=BIGINT_MAX)


class GroupFields(StrictInput):
    name = s.CharField(max_length=100)
    min_choices = Integer(min_value=0, max_value=32767)
    max_choices = Integer(min_value=0, max_value=32767)

    def validate(self, attrs):
        if attrs["min_choices"] > attrs["max_choices"]:
            raise s.ValidationError("Минимум превышает максимум.")
        return attrs


class GroupCreate(GroupFields):
    variant_id = Integer(min_value=1, max_value=BIGINT_MAX)
    options = OptionFields(many=True, required=False)


class CategoryUpdate(CategoryFields):
    expected = CategoryFields(required=False)


class ItemUpdate(ItemFields):
    expected = ItemFields(required=False)


class VariantUpdate(VariantFields):
    expected = VariantFields(required=False)


class GroupUpdate(GroupFields):
    expected = GroupFields(required=False)


class OptionUpdate(OptionFields):
    expected = OptionFields(required=False)


class MenuReceipt(s.Serializer):
    id = s.IntegerField()


class AvailabilityInput(StrictInput):
    is_available = s.BooleanField()

    def to_internal_value(self, data):
        if not isinstance(data, Mapping) or set(data) != {"is_available"} or type(data["is_available"]) is not bool:
            raise s.ValidationError({"is_available": "Укажите только логическое значение is_available."})
        return super().to_internal_value(data)


class PosWaiter(s.Serializer):
    id = s.IntegerField()
    display_name = s.CharField()


class StaffResponse(s.Serializer):
    id = s.IntegerField()
    display_name = s.CharField()
    role = s.ChoiceField(choices=("WAITER", "COOK", "ADMIN"))
    is_active = s.BooleanField()


class StaffReceipt(s.Serializer):
    id = s.IntegerField()


class StaffPinInput(StrictInput):
    pin = Pin(r"^[0-9]{4}\Z", min_length=4, max_length=4, trim_whitespace=False, write_only=True,
              style={"input_type": "password"})


class StaffCreateInput(StaffPinInput):
    display_name = s.CharField(max_length=150)
    role = s.ChoiceField(choices=("WAITER", "COOK", "ADMIN"))


class StaffEditFields(StrictInput):
    display_name = s.CharField(max_length=150, required=False)
    role = s.ChoiceField(choices=("WAITER", "COOK", "ADMIN"), required=False)
    is_active = s.BooleanField(required=False)

    def to_internal_value(self, data):
        if isinstance(data, Mapping) and "is_active" in data and type(data["is_active"]) is not bool:
            raise s.ValidationError("Проверьте поля сотрудника.")
        return super().to_internal_value(data)


class StaffEditInput(StaffEditFields):
    expected = StaffEditFields(required=False)

    def validate(self, attrs):
        fields = attrs.keys() - {"expected"}
        if not fields or ("expected" in attrs and attrs["expected"].keys() != fields):
            raise s.ValidationError("Проверьте поля сотрудника и их исходные значения.")
        return attrs


class DateRangeInput(StrictInput):
    start = s.DateField(required=False)
    end = s.DateField(required=False)

    def validate(self, attrs):
        start, end = attrs.get("start"), attrs.get("end")
        if (start is None) != (end is None) or (start and (start > end or end == date.max or start == date.min)):
            raise s.ValidationError("Укажите допустимые начальную и конечную даты периода.")
        return attrs


class HistoryInput(DateRangeInput):
    order_id = s.IntegerField(min_value=1, max_value=BIGINT_MAX, required=False)
    table_id = s.IntegerField(min_value=1, max_value=BIGINT_MAX, required=False)
    responsible_id = s.IntegerField(min_value=1, max_value=BIGINT_MAX, required=False)
    state = s.ChoiceField(choices=("CLOSED", "CANCELLED"), required=False)


class HistoryRow(OrderSummary):
    closed_at = s.DateTimeField(allow_null=True)
    cancelled_at = s.DateTimeField(allow_null=True)
    closed_total_minor = s.IntegerField(allow_null=True)


class HistoryDetail(OrderResponse):
    closed_at = s.DateTimeField(allow_null=True)
    cancelled_at = s.DateTimeField(allow_null=True)
    payment = RecordedPayment(allow_null=True)


class ReportInput(DateRangeInput):
    period = s.ChoiceField(choices=("today", "yesterday", "week", "month"), required=False)

    def validate(self, attrs):
        super().validate(attrs)
        if "period" in attrs and "start" in attrs:
            raise s.ValidationError("Выберите период или пару дат.")
        return attrs


class ChartRow(s.Serializer):
    bucket = s.CharField()
    revenue_minor = s.IntegerField()


class EmployeeSales(s.Serializer):
    employee_id = s.IntegerField()
    name = s.CharField()
    sales = s.IntegerField()
    revenue_minor = s.IntegerField()


class DishSales(s.Serializer):
    item_id = s.IntegerField()
    name = s.CharField()
    quantity = s.IntegerField()


class SalesReport(s.Serializer):
    start = s.DateField()
    end = s.DateField()
    revenue_minor = s.IntegerField()
    sales = s.IntegerField()
    guests = s.IntegerField()
    average_minor = s.IntegerField()
    cash_minor = s.IntegerField()
    card_minor = s.IntegerField()
    cash_bp = s.IntegerField()
    card_bp = s.IntegerField()
    discount_minor = s.IntegerField()
    cancelled_minor = s.IntegerField()
    chart = ChartRow(many=True)
    employees = EmployeeSales(many=True)
    dishes = DishSales(many=True)


class AuditInput(DateRangeInput):
    actor_id = s.IntegerField(min_value=1, max_value=BIGINT_MAX, required=False)
    order_id = s.IntegerField(min_value=1, max_value=BIGINT_MAX, required=False)
    action = s.CharField(max_length=48, required=False)
    subject_type = s.CharField(max_length=48, required=False)
    subject_ref = s.CharField(max_length=100, required=False)


class AuditResponse(s.Serializer):
    id = s.IntegerField()
    occurred_at = s.DateTimeField()
    actor_id = s.IntegerField()
    actor_name = s.CharField()
    order_id = s.IntegerField(allow_null=True)
    action = s.CharField()
    subject_type = s.CharField()
    subject_ref = s.CharField()
    reason = s.CharField(allow_null=True)
    before_state = s.DictField(allow_null=True)
    after_state = s.DictField(allow_null=True)
