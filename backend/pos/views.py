import json
from datetime import timedelta

from django.contrib.auth import authenticate, login, logout
from django.db.models import Count, OuterRef, Q, Subquery, Sum
from django.db.models.functions import TruncDate
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_protect, ensure_csrf_cookie
from django.views.decorators.http import require_http_methods, require_POST
from rest_framework import mixins, serializers, viewsets
from rest_framework.decorators import action, api_view
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response

from .models import Category, Dish, Employee, Order, OrderItem, Table
from .serializers import (
    CategorySerializer,
    CreateOrderInput,
    DateRange,
    DishSerializer,
    EditOrderInput,
    EmployeeSerializer,
    OrderSerializer,
    PaymentInput,
    StatusInput,
    TableSerializer,
)
from .services import TERMINAL, Conflict, create_order, employee_role, update_order

ADMIN, WAITER, COOK = Employee.Role
S = Order.Status
KITCHEN_STATUSES = (S.NEW, S.ACCEPTED, S.COOKING, S.READY)


def require_role(user, *roles):
    if employee_role(user) not in roles:
        raise PermissionDenied("Недостаточно прав для этого действия.")


def session_user(user):
    if not user.is_authenticated:
        return None
    return {"id": user.pk, "username": user.username,
            "name": user.get_full_name() or user.username, "role": employee_role(user)}


@ensure_csrf_cookie
@csrf_protect
@require_http_methods(["GET", "POST"])
def session(request):
    if request.method == "GET":
        return JsonResponse({"user": session_user(request.user),
                             "today": timezone.localdate().isoformat(),
                             "timezone": str(timezone.get_current_timezone())})
    try:
        body = json.loads(request.body)
        username, password = body["username"], body["password"]
        if not isinstance(username, str) or not isinstance(password, str):
            raise TypeError
    except (ValueError, KeyError, TypeError):
        return JsonResponse({"detail": "Укажите логин и пароль."}, status=400)
    user = authenticate(request, username=username, password=password)
    if user is None:
        return JsonResponse({"detail": "Неверный логин или пароль."}, status=401)
    login(request, user)
    return JsonResponse({"user": session_user(user)})


@csrf_protect
@require_POST
def sign_out(request):
    logout(request)
    return JsonResponse({"user": None})


class CatalogView(mixins.ListModelMixin, mixins.CreateModelMixin,
                  mixins.UpdateModelMixin, viewsets.GenericViewSet):
    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        if request.method not in ("GET", "HEAD", "OPTIONS"):
            require_role(request.user, ADMIN)


class CategoryView(CatalogView):
    queryset = Category.objects.all()
    serializer_class = CategorySerializer


class DishView(CatalogView):
    queryset = Dish.objects.all()
    serializer_class = DishSerializer


class EmployeeView(CatalogView):
    queryset = Employee.objects.filter(is_superuser=False).order_by("username")
    serializer_class = EmployeeSerializer

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        require_role(request.user, ADMIN)

    def perform_update(self, serializer):
        if serializer.instance.pk == self.request.user.pk and (
            serializer.validated_data.get("role", ADMIN) != ADMIN
            or not serializer.validated_data.get("is_active", True)
        ):
            raise ValidationError("Нельзя отключить свою учётную запись или изменить её роль.")
        serializer.save()


class TableView(mixins.ListModelMixin, viewsets.GenericViewSet):
    serializer_class = TableSerializer

    def get_queryset(self):
        require_role(self.request.user, ADMIN, WAITER)
        active = Order.objects.filter(table=OuterRef("pk")).exclude(status__in=TERMINAL)
        return Table.objects.annotate(active_order=Subquery(active.values("pk")[:1]))


def order_queryset():
    return Order.objects.select_related("table", "employee").prefetch_related("items")


class OrderFilters(DateRange):
    status = serializers.ChoiceField(choices=S.choices, required=False)
    active = serializers.BooleanField(required=False)
    kitchen = serializers.BooleanField(required=False)
    search = serializers.CharField(max_length=120, required=False, allow_blank=True)
    page = serializers.IntegerField(min_value=1, max_value=100_000, default=1)


class OrderView(viewsets.GenericViewSet, mixins.RetrieveModelMixin):
    serializer_class = OrderSerializer

    def get_queryset(self):
        queryset = order_queryset()
        if employee_role(self.request.user) == COOK:
            queryset = queryset.filter(status__in=KITCHEN_STATUSES)
        return queryset

    def list(self, request):
        filters = OrderFilters(data=request.query_params)
        filters.is_valid(raise_exception=True)
        data = filters.validated_data
        queryset = self.get_queryset()
        if data.get("active"):
            queryset = queryset.exclude(status__in=TERMINAL)
        if data.get("kitchen"):
            queryset = queryset.filter(status__in=KITCHEN_STATUSES)
        if "status" in data:
            queryset = queryset.filter(status=data["status"])
        if "start" in data:
            queryset = queryset.filter(created_at__date__gte=data["start"])
        if "end" in data:
            queryset = queryset.filter(created_at__date__lte=data["end"])
        search = data.get("search", "").lstrip("#").strip()
        if search:
            if search.isascii() and search.isdecimal() and len(search) <= 18:
                queryset = queryset.filter(Q(pk=int(search)) | Q(table__number=int(search)))
            else:
                # SQLite's default case-insensitive lookup covers ASCII only.
                needle = search.casefold()
                candidates = queryset.values_list("pk", "comment", "items__name")
                matches = {pk for pk, comment, name in candidates
                           if needle in comment.casefold() or needle in (name or "").casefold()}
                queryset = queryset.filter(pk__in=matches)
        offset = (data["page"] - 1) * 25
        return Response({"count": queryset.count(), "orders": self.get_serializer(
            queryset[offset:offset + 25], many=True).data})

    def create(self, request):
        require_role(request.user, ADMIN, WAITER)
        form = CreateOrderInput(data=request.data)
        form.is_valid(raise_exception=True)
        order, created = create_order(request.user, **form.validated_data)
        return Response(self.get_serializer(order).data, status=201 if created else 200)

    def change(self, request, serializer, action_name):
        form = serializer(data=request.data)
        form.is_valid(raise_exception=True)
        order = self.get_object()
        try:
            order = update_order(order.pk, request.user, action=action_name, **form.validated_data)
        except Order.DoesNotExist as exc:
            raise Conflict("Заказ больше недоступен.") from exc
        return Response(self.get_serializer(order).data)

    @action(detail=True, methods=["post"])
    def edit(self, request, pk=None):
        require_role(request.user, ADMIN, WAITER)
        return self.change(request, EditOrderInput, "edit")

    @action(detail=True, methods=["post"], url_path="status")
    def set_status(self, request, pk=None):
        form = StatusInput(data=request.data)
        form.is_valid(raise_exception=True)
        target = form.validated_data["status"]
        if target in (S.ACCEPTED, S.COOKING, S.READY):
            require_role(request.user, ADMIN, COOK)
        else:
            require_role(request.user, ADMIN, WAITER)
        return self.change(request, StatusInput, "status")

    @action(detail=True, methods=["post"])
    def payment(self, request, pk=None):
        require_role(request.user, ADMIN, WAITER)
        return self.change(request, PaymentInput, "payment")


@api_view(["GET"])
def report(request):
    require_role(request.user, ADMIN, WAITER)
    form = DateRange(data=request.query_params)
    form.is_valid(raise_exception=True)
    today = timezone.localdate()
    end = form.validated_data.get("end", today)
    start = form.validated_data.get("start", end - timedelta(days=6))
    if not 0 <= (end - start).days <= 365:
        raise ValidationError("Выберите период не длиннее 366 дней.")
    sales = Order.objects.filter(status=S.COMPLETED, paid_at__isnull=False,
                                 completed_at__date__range=(start, end)).exclude(payment="")
    totals = sales.aggregate(revenue=Sum("total", default=0), sales=Count("pk"))
    grouped = sales.annotate(day=TruncDate("completed_at")).values("day").annotate(
        revenue=Sum("total"), sales=Count("pk")).order_by("day")
    days = {row["day"]: row for row in grouped}
    series = []
    for offset in range((end - start).days + 1):
        day = start + timedelta(days=offset)
        series.append(days.get(day, {"day": day, "revenue": 0, "sales": 0}))
    popular = OrderItem.objects.filter(order__in=sales).values("dish_id", "name").annotate(
        quantity=Sum("quantity")).order_by("-quantity", "name")[:10]
    return Response({
        **totals,
        "average": (totals["revenue"] + totals["sales"] // 2) // totals["sales"] if totals["sales"] else 0,
        "active": Order.objects.exclude(status__in=TERMINAL).count(),
        "orders": Order.objects.filter(created_at__date__range=(start, end)).count(),
        "start": start, "end": end, "series": series, "popular": list(popular),
    })
