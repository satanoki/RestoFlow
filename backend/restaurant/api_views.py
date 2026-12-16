from uuid import UUID

from django.contrib.auth import authenticate, login, logout
from django.db import transaction
from django.middleware.csrf import get_token
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import (
    OpenApiParameter,
    PolymorphicProxySerializer,
    extend_schema,
)
from rest_framework.exceptions import NotFound, ParseError, ValidationError
from rest_framework.permissions import AllowAny
from rest_framework.renderers import BaseRenderer, JSONRenderer
from rest_framework.response import Response
from rest_framework.views import APIView

from . import api_serializers as s
from . import (
    audit_queries,
    employee_service,
    history_queries,
    menu_search,
    menu_service,
    report_csv,
    report_service,
)
from . import order_queries as queries
from . import order_service as services
from .access import HISTORY, KITCHEN_WORK, OFFICE, ORDER_WORK, require_context
from .api_errors import Conflict, LoginFailed, PinLoginReporterFilter
from .models import (
    Employee,
    ItemModifier,
    ItemModifierGroup,
    MenuCategory,
    MenuItem,
    MenuVariant,
    OrderLine,
    SalesOrder,
)

CSRF = OpenApiParameter("X-CSRFToken", OpenApiTypes.STR, OpenApiParameter.HEADER, required=True,
                        description="Токен из GET /api/auth/csrf/. После входа получите новый токен.")
UUID_HEADER = OpenApiParameter("Idempotency-Key", OpenApiTypes.UUID, OpenApiParameter.HEADER, required=True,
                              description="UUID изменяющей команды. При сетевом повторе сохраните UUID и тело.")
COMMAND_CONTEXT = OpenApiParameter(
    "X-RestoFlow-Command-Context", OpenApiTypes.STR, OpenApiParameter.HEADER,
    description="Исходный сотрудник и модуль в формате id:module, например 7:POS. "
                "При несовпадении с текущей сессией команда отклоняется с 409.",
)
RETRY_AFTER = OpenApiParameter("Retry-After", OpenApiTypes.INT, OpenApiParameter.HEADER,
                               response=[429], description="Оставшееся время в секундах.")
READ_ERRORS = {401: s.ErrorResponse, 403: s.ErrorResponse, 404: s.ErrorResponse}
WRITE_ERRORS = {**READ_ERRORS, 400: s.ErrorResponse, 409: s.ErrorResponse, 415: s.ErrorResponse}
ADMIN_POS = {(Employee.Role.ADMIN, "POS")}
DELETE_VERSION = OpenApiParameter("version", OpenApiTypes.INT, required=True,
                                  description="Ожидаемая версия открытого заказа.")


def command_schema(request, response, description, *, status_code=200):
    responses = {status_code: response, **WRITE_ERRORS}
    if request in (s.StaffCreateInput, s.StaffPinInput):
        responses[503] = s.ErrorResponse
    return extend_schema(request=request, responses=responses, parameters=[CSRF, UUID_HEADER, COMMAND_CONTEXT],
                         description=description)


def employee_data(request):
    return {"id": request.user.pk, "display_name": request.user.display_name, "role": request.user.role,
            "module": request.session["work_module"]}


class CsrfView(APIView):
    permission_classes = (AllowAny,)
    authentication_classes = ()

    @extend_schema(responses={200: s.CsrfResponse}, description="Получить CSRF-токен перед изменяющим запросом.")
    @method_decorator(never_cache)
    def get(self, request):
        return Response({"csrf_token": get_token(request)})


@method_decorator(csrf_protect, name="dispatch")
@method_decorator(sensitive_post_parameters(), name="dispatch")
class LoginView(APIView):
    permission_classes = (AllowAny,)
    authentication_classes = ()

    @sensitive_variables()
    def dispatch(self, request, *args, **kwargs):
        request.exception_reporter_filter = PinLoginReporterFilter()
        try:
            return super().dispatch(request, *args, **kwargs)
        except Exception as error:
            # Keep the error type and stack without logging a message that may embed credentials.
            failure = RuntimeError(f"Unexpected PIN login failure ({type(error).__name__}).")
            failure = failure.with_traceback(error.__traceback__)
        raise failure

    @extend_schema(
        parameters=[CSRF, RETRY_AFTER], request=s.LoginInput,
        responses={200: s.EmployeeResponse, 400: s.ErrorResponse, 401: s.ErrorResponse, 403: s.ErrorResponse,
                   415: s.ErrorResponse, 429: s.ErrorResponse, 503: s.ErrorResponse},
        description="Войти по персональному PIN в разрешённый рабочий модуль. Вход меняет ID сессии и CSRF-токен.",
    )
    @method_decorator(never_cache)
    @sensitive_variables()
    def post(self, request):
        try:
            data = s.LoginInput(data=request.data)
        except ParseError:
            raise ParseError("Некорректный JSON запроса входа.") from None
        if not data.is_valid():
            raise ValidationError({"login": "Проверьте PIN и рабочий модуль."})
        # Django redacts password in user_login_failed credentials.
        employee = authenticate(request._request, password=data.validated_data["pin"],
                                module=data.validated_data["module"])
        if employee is None:
            raise LoginFailed()
        logout(request._request)
        login(request._request, employee)
        request.session["auth_version"] = employee.auth_version
        request.session["work_module"] = data.validated_data["module"]
        request.user = employee
        return Response(employee_data(request))


class MeView(APIView):
    @extend_schema(responses={200: s.EmployeeResponse, 401: s.ErrorResponse},
                   description="Текущий сотрудник и рабочий модуль.")
    @method_decorator(never_cache)
    def get(self, request):
        return Response(employee_data(request))


@method_decorator(csrf_protect, name="dispatch")
class LogoutView(APIView):
    @extend_schema(parameters=[CSRF], request=None, responses={204: None, 401: s.ErrorResponse, 403: s.ErrorResponse},
                   description="Завершить текущую сессию.")
    def post(self, request):
        logout(request._request)
        return Response(status=204)


@method_decorator(never_cache, name="dispatch")
class MenuView(APIView):
    @extend_schema(
        parameters=[OpenApiParameter(
            "q", OpenApiTypes.STR, description="Название блюда по всем категориям, до 160 символов. "
            "Поддерживаются частичные совпадения, опечатки и раскладка RU/EN.",
        )],
        responses={200: PolymorphicProxySerializer(
            component_name="CatalogCategory", serializers=[s.MenuCategory, s.KitchenCategory],
            resource_type_field_name=None, many=True,
        ), 400: s.ErrorResponse, **READ_ERRORS},
        description="is_available — собственный флаг, is_orderable — возможность заказа. В Kitchen без цен и доплат.",
    )
    def get(self, request):
        serializer = s.KitchenCategory if request.session["work_module"] == "Kitchen" else s.MenuCategory
        query = request.query_params.get("q", "")
        if len(query) > 160:
            raise ValidationError({"q": "Не более 160 символов."})
        return Response(serializer(menu_search.search(menu_service.catalog(), query), many=True).data)


@method_decorator(never_cache, name="dispatch")
class FloorView(APIView):
    @extend_schema(
        responses={200: s.FloorResponse(many=True), 400: s.ErrorResponse, **READ_ERRORS},
        parameters=[OpenApiParameter("mine", OpenApiTypes.BOOL, description="Фильтр «Мои столы» официанта.")],
        description="Карта зала. Официант в POS/Waiter, администратор в POS.",
    )
    def get(self, request):
        require_context(request, ORDER_WORK)
        value = request.query_params.get("mine", "false")
        if value not in {"true", "false"}:
            raise ValidationError({"mine": "Ожидается true или false."})
        return Response(s.FloorResponse(queries.floor_data(request.user, value == "true"), many=True).data)


@method_decorator(never_cache, name="dispatch")
class OrderView(APIView):
    @extend_schema(responses={200: s.OrderResponse, **READ_ERRORS},
                   description="Открытые заказы в POS/Waiter; закрытые и отменённые — по правам истории.")
    @transaction.atomic
    def get(self, request, order_id):
        require_context(request, ORDER_WORK | HISTORY)
        order = queries.get_order(order_id, locked=True)
        require_context(request, ORDER_WORK if order.state == SalesOrder.State.OPEN else HISTORY)
        queries.require_order_scope(order, request.user, request.session["work_module"])
        return Response(s.OrderResponse(queries.order_details(order)).data)


@method_decorator(never_cache, name="dispatch")
class KitchenView(APIView):
    @extend_schema(responses={200: s.KitchenBatchResponse(many=True), **READ_ERRORS},
                   description="Активные партии повару и администратору в Kitchen, без финансов.")
    def get(self, request):
        require_context(request, KITCHEN_WORK)
        return Response(s.KitchenBatchResponse(queries.kitchen_data(), many=True).data)


@method_decorator(never_cache, name="dispatch")
class SaleView(APIView):
    @extend_schema(responses={200: s.SaleResponse, **READ_ERRORS},
                   description="Закрытая продажа. Администратор в Office, официант для своего заказа в POS/Waiter.")
    def get(self, request, order_id):
        require_context(request, HISTORY)
        order = history_queries.history_order(request.user, request.session["work_module"], order_id)
        return Response(s.SaleResponse(queries.sale_data(order)).data)


def command_input(request, serializer):
    context = request.headers.get(COMMAND_CONTEXT.name)
    if context is not None and context != f"{request.user.pk}:{request.session['work_module']}":
        raise Conflict("Рабочая сессия изменилась. Команда не выполнена.", code="session_context_changed")
    header = request.headers.get("Idempotency-Key", "")
    try:
        key = UUID(header)
        if str(key) != header.lower():
            raise ValueError
    except ValueError as error:
        raise ValidationError({"idempotency_key": "Укажите UUID в заголовке Idempotency-Key."}) from error
    data = request.query_params if request.method == "DELETE" else request.data
    incoming = serializer(data=data)
    incoming.is_valid(raise_exception=True)
    payload = incoming.validated_data
    return key, payload


class CommandView(APIView):
    roles = ORDER_WORK
    input_serializer = s.VersionInput
    success_status = 200
    operation = ""

    def run(self, request, target, action, *, input_serializer=None, authorize=None, operation=None):
        require_context(request, self.roles)
        module = request.session["work_module"]
        key, payload = command_input(request, input_serializer or self.input_serializer)
        status, receipt = services.execute(
            request.user, module, operation or self.operation, key, target, payload,
            lambda order: action(order, **payload), self.success_status, authorize=authorize,
        )
        return Response(receipt, status=status)


@method_decorator(never_cache, name="dispatch")
class PosWaitersView(APIView):
    @extend_schema(responses={200: s.PosWaiter(many=True), **READ_ERRORS},
                   description="Только администратор в POS. Активные официанты для назначения ответственным.")
    def get(self, request):
        require_context(request, ADMIN_POS)
        rows = (Employee.objects.filter(role=Employee.Role.WAITER, is_active=True)
                .order_by("display_name", "id").values("id", "display_name"))
        return Response(s.PosWaiter(rows, many=True).data)


@method_decorator(never_cache, name="dispatch")
class OpenTableView(CommandView):
    input_serializer = s.OpenTableInput
    success_status = 201
    operation = "open_table"

    @extend_schema(parameters=[s.OrderListInput],
                   responses={200: s.OrderSummary(many=True), 400: s.ErrorResponse, **READ_ERRORS},
                   description="Открытые заказы с фильтром по каналу. Навынос доступен в POS.")
    def get(self, request):
        require_context(request, ORDER_WORK)
        incoming = s.OrderListInput(data=request.query_params)
        incoming.is_valid(raise_exception=True)
        orders = queries.open_orders(request.session["work_module"], **incoming.validated_data)
        return Response(s.OrderSummary(orders, many=True).data)

    @command_schema(s.OpenTableInput, s.OpenResponse, "Зал (по умолчанию): обязателен table_id. В POS администратор "
                    "также передаёт responsible_id из GET /api/pos/waiters/. Официант его не передаёт. "
                    "Навынос доступен только в POS: передайте только channel=TAKEAWAY.", status_code=201)
    def post(self, request):
        def action(order, channel=None, **data):
            if channel == SalesOrder.Channel.TAKEAWAY:
                require_context(request, {(Employee.Role.WAITER, "POS"), *ADMIN_POS})
                return services.open_takeaway(request.user)
            return services.open_table(request.user, **data)

        return self.run(request, {}, action)


class AddLineView(CommandView):
    input_serializer = s.AddLineInput
    success_status = 201
    operation = "add_line"

    @command_schema(s.AddLineInput, s.AddLineResponse, "Добавить блюдо в POS/Waiter по серверным ценам.",
                    status_code=201)
    def post(self, request, order_id):
        return self.run(request, {"order_id": order_id}, services.add_line)


class LineView(CommandView):
    @command_schema(s.EditLineInput, PolymorphicProxySerializer(
        component_name="LineChangeResponse", serializers=[s.EditLineResponse, s.DeleteLineResponse],
        resource_type_field_name=None,
    ), "Обязательны version и хотя бы одно изменение. Для отправленной строки разрешён только guest_no. "
       "Для отмены черновика передайте только version и quantity=0. Последний черновик ранее отправленного "
       "заказа отменяется командой отмены заказа.")
    def patch(self, request, order_id, line_no):
        return self.run(request, {"order_id": order_id, "line_no": line_no},
                        lambda order, **data: services.update_line(
                            order, line_no=line_no, actor=request.user, module=request.session["work_module"], **data,
                        ),
                        input_serializer=s.EditLineInput, operation="update_line")

    @extend_schema(parameters=[CSRF, UUID_HEADER, COMMAND_CONTEXT, DELETE_VERSION],
                   responses={200: s.DeleteLineResponse, **WRITE_ERRORS},
                   description="Удалить черновик. Последний черновик ранее отправленного заказа отменяется командой "
                               "отмены заказа. Для отправленной строки используется команда отмены строки.")
    def delete(self, request, order_id, line_no):
        return self.run(request, {"order_id": order_id, "line_no": line_no},
                        lambda order, **data: services.delete_line(
                            order, line_no=line_no, actor=request.user, module=request.session["work_module"], **data,
                        ),
                        input_serializer=s.DeleteVersionInput, operation="delete_line")


class CancelLineView(CommandView):
    roles = ADMIN_POS
    input_serializer = s.ReasonInput
    operation = "cancel_sent_line"

    @command_schema(s.ReasonInput, s.DeleteLineResponse, "Отменить отправленную строку. Администратор в POS.")
    def post(self, request, order_id, line_no):
        return self.run(request, {"order_id": order_id, "line_no": line_no},
                        lambda order, **data: services.delete_line(
                            order, line_no=line_no, actor=request.user, module=request.session["work_module"],
                            sent=True, **data,
                        ))


class ReplaceLineView(CommandView):
    roles = ADMIN_POS
    input_serializer = s.ReplacementInput
    operation = "replace_line"
    success_status = 201

    @command_schema(s.ReplacementInput, s.AddLineResponse, "Атомарно отменить отправленную строку и создать черновик. "
                    "Администратор в POS.", status_code=201)
    def post(self, request, order_id, line_no):
        return self.run(request, {"order_id": order_id, "line_no": line_no},
                        lambda order, **data: services.replace_line(order, line_no=line_no, **data))


class GuestsView(CommandView):
    operation = "add_guest"
    success_status = 201

    @command_schema(s.VersionInput, s.GuestCommandResponse, "Добавить гостя.", status_code=201)
    def post(self, request, order_id):
        return self.run(request, {"order_id": order_id}, services.add_guest)


class GuestView(CommandView):
    operation = "remove_guest"
    input_serializer = s.DeleteVersionInput

    @extend_schema(parameters=[CSRF, UUID_HEADER, COMMAND_CONTEXT, DELETE_VERSION],
                   responses={200: s.GuestCommandResponse, **WRITE_ERRORS},
                   description="Логически удалить пустого гостя. В заказе должен остаться хотя бы один гость.")
    def delete(self, request, order_id, guest_no):
        return self.run(request, {"order_id": order_id, "guest_no": guest_no},
                        lambda order, **data: services.remove_guest(order, guest_no=guest_no, **data))


class CancelOrderView(CommandView):
    input_serializer = s.OptionalReasonInput
    operation = "cancel_order"

    @command_schema(s.OptionalReasonInput, s.OrderStateResponse, "Отменить заказ. После отправки доступно только "
                    "администратору в POS и требуется причина.")
    def post(self, request, order_id):
        return self.run(request, {"order_id": order_id},
                        lambda order, **data: services.cancel_order(
                            order, actor=request.user, module=request.session["work_module"], **data,
                        ),
                        authorize=lambda order: services.require_cancel_permission(
                            request.user, request.session["work_module"], order,
                        ))


class DiscountView(CommandView):
    roles = ADMIN_POS
    input_serializer = s.DiscountInput
    operation = "set_discount"

    @command_schema(s.DiscountInput, s.DiscountResponse, "Установить общую скидку в базисных пунктах. "
                    "Администратор в POS.")
    def post(self, request, order_id):
        return self.run(request, {"order_id": order_id}, services.set_discount)


class MoveOrderView(CommandView):
    input_serializer = s.MoveOrderInput
    operation = "move_order"

    @command_schema(s.MoveOrderInput, s.MoveOrderResponse, "Перенести заказ зала на свободный стол.")
    def post(self, request, order_id):
        return self.run(request, {"order_id": order_id}, services.move_order)


class ResponsibleView(CommandView):
    roles = ADMIN_POS
    input_serializer = s.ResponsibleInput
    operation = "change_responsible"

    @command_schema(s.ResponsibleInput, s.ResponsibleResponse, "Назначить действующего официанта. Администратор в POS.")
    def post(self, request, order_id):
        return self.run(request, {"order_id": order_id}, services.change_responsible)


class SendBatchView(CommandView):
    input_serializer = s.SendBatchInput
    success_status = 201
    operation = "send_batch"

    @command_schema(s.SendBatchInput, s.BatchResponse, "Отправить выбранные черновики в POS/Waiter.", status_code=201)
    def post(self, request, order_id):
        return self.run(request, {"order_id": order_id},
                        lambda order, **data: services.send_batch(request.user, order, **data))


class CourseView(CommandView):
    operation = "release_course"

    @command_schema(s.VersionInput, s.CourseResponse, "Выпустить ожидающий курс 1–3 в POS/Waiter.")
    def post(self, request, order_id, course_no):
        if not 1 <= course_no <= 3:
            raise NotFound("Курс не найден.")
        return self.run(request, {"order_id": order_id, "course_no": course_no},
                        lambda order, **data: services.release_course(order, course_no=course_no, **data))


class BatchReadyView(CommandView):
    roles = KITCHEN_WORK
    operation = "batch_ready"
    input_serializer = s.BatchReadyInput

    @command_schema(s.BatchReadyInput, s.BatchResponse,
                    "Kitchen. Передайте все номера QUEUED с выпущенным курсом одной партии и версию заказа. "
                    "Точный повтор исходным исполнителем возвращает квитанцию и после закрытия заказа.")
    def post(self, request, order_id, batch_no):
        return self.run(request, {"order_id": order_id, "batch_no": batch_no},
                        lambda order, version, line_nos: services.ready_batch(order, version, batch_no, line_nos))


class ReadyView(CommandView):
    roles = KITCHEN_WORK
    operation = "ready"

    @command_schema(s.VersionInput, s.TransitionResponse,
                    "Отметить готовность всей строки после выпуска курса. Kitchen. "
                    "Точный повтор исходным исполнителем возвращает квитанцию и после закрытия заказа.")
    def post(self, request, order_id, line_no):
        return self.run(request, {"order_id": order_id, "line_no": line_no},
                        lambda order, version: services.change_line(order, version, line_no,
                                                                  OrderLine.State.READY, OrderLine.State.QUEUED))


class ServeView(CommandView):
    input_serializer = s.ServeInput
    operation = "serve"

    @command_schema(s.ServeInput, s.TransitionResponse, "Подать готовую строку или исправить подачу в POS/Waiter.")
    def post(self, request, order_id, line_no):
        def action(order, version, target_state):
            expected = OrderLine.State.READY if target_state == OrderLine.State.SERVED else OrderLine.State.SERVED
            return services.change_line(order, version, line_no, target_state, expected)

        return self.run(request, {"order_id": order_id, "line_no": line_no}, action)


@method_decorator(never_cache, name="dispatch")
class BillView(CommandView):
    operation = "request_bill"

    @extend_schema(responses={200: s.BillResponse, 409: s.ErrorResponse, **READ_ERRORS},
                   description="Актуальный общий пречек без внутренних полей. POS/Waiter.")
    @transaction.atomic
    def get(self, request, order_id):
        require_context(request, ORDER_WORK)
        order = queries.get_order(order_id, locked=True)
        queries.require_order_scope(order, request.user, request.session["work_module"])
        if order.state != SalesOrder.State.OPEN or order.bill_requested_at is None:
            raise Conflict("У заказа нет активного пречека.")
        return Response(s.BillResponse(queries.bill_data(order)).data)

    @command_schema(s.VersionInput, s.BillCommandResponse, "Запросить общий счёт в POS/Waiter, без черновиков.")
    def post(self, request, order_id):
        return self.run(request, {"order_id": order_id},
                        lambda order, **data: services.set_bill(order, request=True, **data))


class CancelBillView(CommandView):
    operation = "cancel_bill"

    @command_schema(s.VersionInput, s.CommandResponse, "Отменить действующий пречек в POS/Waiter.")
    def post(self, request, order_id):
        return self.run(request, {"order_id": order_id},
                        lambda order, **data: services.set_bill(order, request=False, **data))


class PaymentView(CommandView):
    input_serializer = s.PaymentInput
    operation = "close"

    @command_schema(s.PaymentInput, s.CloseResponse,
                    "Принять оплату или закрыть нулевой заказ в POS/Waiter и вернуть итоговый чек. "
                    "Повтор исходной команды тем же сотрудником в исходном модуле возвращает тот же документ.")
    @transaction.atomic
    def post(self, request, order_id):
        response = self.run(request, {"order_id": order_id},
                            lambda order, **data: services.close_order(request.user, order, **data))
        order = queries.get_order(order_id)
        response.data = s.CloseResponse({**response.data, "sale": queries.sale_data(order)}).data
        return response


def menu_command(request, model, method, serializer, pk=None):
    allowed = OFFICE | KITCHEN_WORK if method == "availability" else OFFICE
    require_context(request, allowed)
    key, payload = command_input(request, serializer)
    status, receipt = menu_service.execute(request.user, model, method, key, pk, payload)
    return Response(receipt, status=status)


def office_views(model, create, update, label):
    class Collection(APIView):
        @command_schema(create, s.MenuReceipt, f"Office. Создать объект меню ({label}).", status_code=201)
        def post(self, request):
            return menu_command(request, model, "create", create)

    class Detail(APIView):
        @command_schema(update, s.MenuReceipt, f"Office. Изменить объект меню ({label}). "
                        "При переданном expected несовпадение исходных полей даёт 409.")
        def put(self, request, object_id):
            return menu_command(request, model, "update", update, object_id)

        @command_schema(None, s.MenuReceipt, f"Office. Архивировать объект меню ({label}) без удаления истории.")
        def delete(self, request, object_id):
            return menu_command(request, model, "archive", s.StrictInput, object_id)

    return Collection.as_view(), Detail.as_view()


category_create, category_detail = office_views(MenuCategory, s.CategoryFields, s.CategoryUpdate, "категория")
item_create, item_detail = office_views(MenuItem, s.ItemCreate, s.ItemUpdate, "блюдо с первым вариантом")
variant_create, variant_detail = office_views(MenuVariant, s.VariantCreate, s.VariantUpdate, "вариант")
group_create, group_detail = office_views(ItemModifierGroup, s.GroupCreate, s.GroupUpdate, "группа модификаторов")
option_create, option_detail = office_views(ItemModifier, s.OptionCreate, s.OptionUpdate, "модификатор")


class AvailabilityView(APIView):
    model = None

    @command_schema(s.AvailabilityInput, s.MenuReceipt, "Kitchen или Office. Установить собственный флаг доступности.")
    def post(self, request, object_id):
        return menu_command(request, self.model, "availability", s.AvailabilityInput, object_id)


@method_decorator(never_cache, name="dispatch")
@method_decorator(sensitive_post_parameters(), name="dispatch")
class StaffView(APIView):
    @sensitive_variables()
    def dispatch(self, request, *args, **kwargs):
        request.exception_reporter_filter = PinLoginReporterFilter()
        try:
            return super().dispatch(request, *args, **kwargs)
        except Exception as error:
            failure = RuntimeError(f"Unexpected staff operation failure ({type(error).__name__}).")
            failure = failure.with_traceback(error.__traceback__)
        raise failure

    @sensitive_variables()
    def change(self, request, serializer, operation, pk=None):
        require_context(request, OFFICE)
        try:
            key, data = command_input(request, serializer)
        except (ValidationError, ParseError):
            raise ValidationError("Проверьте поля сотрудника и UUID команды.") from None
        status, receipt = employee_service.execute(request.user, operation, key, pk, data)
        return Response(receipt, status=status)


class StaffListView(StaffView):
    @extend_schema(responses={200: s.StaffResponse(many=True), **READ_ERRORS}, description="Office. Сотрудники.")
    def get(self, request):
        require_context(request, OFFICE)
        employees = Employee.objects.order_by("id").only("id", "display_name", "role", "is_active")
        return Response(s.StaffResponse(employees, many=True).data)

    @command_schema(s.StaffCreateInput, s.StaffReceipt, "Office. Создать сотрудника с PIN из четырёх цифр.",
                    status_code=201)
    def post(self, request):
        return self.change(request, s.StaffCreateInput, "employee_created")


class StaffDetailView(StaffView):
    @extend_schema(responses={200: s.StaffResponse, **READ_ERRORS}, description="Office. Карточка сотрудника.")
    def get(self, request, employee_id):
        require_context(request, OFFICE)
        return Response(s.StaffResponse(employee_service.get_employee(employee_id)).data)

    @command_schema(s.StaffEditInput, s.StaffReceipt,
                    "Office. Передайте хотя бы одно поле из display_name, role, is_active. "
                    "В expected укажите исходные значения тех же полей. При несовпадении возвращается 409.")
    def patch(self, request, employee_id):
        return self.change(request, s.StaffEditInput, "employee_updated", employee_id)


class StaffPinView(StaffView):
    @command_schema(s.StaffPinInput, s.StaffReceipt, "Office. Сбросить PIN и отозвать прежние сеансы.")
    def post(self, request, employee_id):
        return self.change(request, s.StaffPinInput, "employee_pin_reset", employee_id)


def query_input(request, serializer):
    incoming = serializer(data=request.query_params)
    incoming.is_valid(raise_exception=True)
    return incoming.validated_data


@method_decorator(never_cache, name="dispatch")
class HistoryView(APIView):
    @extend_schema(parameters=[s.HistoryInput], responses={200: s.HistoryRow(many=True), 400: s.ErrorResponse,
                                                          **READ_ERRORS},
                   description="История по времени закрытия или отмены. Office — все, официант — свои.")
    def get(self, request):
        require_context(request, HISTORY)
        rows = history_queries.history(request.user, request.session["work_module"],
                                       **query_input(request, s.HistoryInput))
        return Response(s.HistoryRow(rows, many=True).data)


@method_decorator(never_cache, name="dispatch")
class HistoryDetailView(APIView):
    @extend_schema(responses={200: s.HistoryDetail, **READ_ERRORS}, description="Снимки заказа и данные оплаты.")
    def get(self, request, order_id):
        require_context(request, HISTORY)
        order = history_queries.history_order(request.user, request.session["work_module"], order_id)
        return Response(s.HistoryDetail(history_queries.history_details(order)).data)


@method_decorator(never_cache, name="dispatch")
class TicketView(APIView):
    @extend_schema(responses={200: s.KitchenBatchResponse, **READ_ERRORS},
                   description="Kitchen. Тикет активной партии с комментариями, без цен и оплаты.")
    @transaction.atomic
    def get(self, request, order_id, batch_no):
        require_context(request, KITCHEN_WORK)
        try:
            queries.get_order(order_id, locked=True)
        except NotFound:
            raise NotFound("Партия не найдена.") from None
        batches = queries.kitchen_data(order_id=order_id, batch_no=batch_no)
        if not batches:
            raise NotFound("Партия не найдена.")
        return Response(s.KitchenBatchResponse(batches[0]).data)


def sales_report(request):
    require_context(request, OFFICE)
    return report_service.report(**query_input(request, s.ReportInput))


@method_decorator(never_cache, name="dispatch")
class ReportView(APIView):
    @extend_schema(parameters=[s.ReportInput], responses={200: s.SalesReport, 400: s.ErrorResponse, **READ_ERRORS},
                   description="Office. Продажи по Москве. По умолчанию сегодня. Деньги в копейках, доли в б.п.")
    def get(self, request):
        return Response(s.SalesReport(sales_report(request)).data)


class CsvRenderer(BaseRenderer):
    media_type = "text/csv"
    format = "csv"
    charset = "utf-8"

    def render(self, data, accepted_media_type=None, renderer_context=None):
        response = renderer_context["response"]
        if response.exception:
            response["Content-Type"] = "application/json"
            return JSONRenderer().render(data)
        return report_csv.export(data)


@method_decorator(never_cache, name="dispatch")
class ReportCsvView(APIView):
    renderer_classes = (CsvRenderer,)

    @extend_schema(parameters=[s.ReportInput], responses={
        (200, "text/csv"): OpenApiTypes.BINARY,
        **{(code, "application/json"): s.ErrorResponse for code in (400, 401, 403, 406)},
    },
                   description="Office. Те же фильтры и показатели в CSV с BOM, суммы в рублях.")
    def get(self, request):
        return Response(sales_report(request), headers={"Content-Disposition": 'attachment; filename="sales.csv"'})


@method_decorator(never_cache, name="dispatch")
class AuditView(APIView):
    @extend_schema(parameters=[s.AuditInput], responses={200: s.AuditResponse(many=True), 400: s.ErrorResponse,
                                                        **READ_ERRORS},
                   description="Office. Журнал по фактическому исполнителю, объекту, заказу, действию и периоду.")
    def get(self, request):
        require_context(request, OFFICE)
        rows = audit_queries.events(**query_input(request, s.AuditInput))
        return Response(s.AuditResponse(rows, many=True).data)
