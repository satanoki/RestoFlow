from importlib.resources import files

from django.http import FileResponse, Http404
from django.urls import path
from django.views.decorators.http import require_safe
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView

from restaurant import api_views as api


SWAGGER_ASSETS = {
    "swagger-ui.css": "text/css",
    "swagger-ui-bundle.js": "text/javascript",
    "swagger-ui-standalone-preset.js": "text/javascript",
    "favicon-32x32.png": "image/png",
}


@require_safe
def swagger_asset(request, filename):
    if filename not in SWAGGER_ASSETS:
        raise Http404
    directory = files("drf_spectacular_sidecar").joinpath("static", "drf_spectacular_sidecar", "swagger-ui-dist")
    response = FileResponse(directory.joinpath(filename).open("rb"), content_type=SWAGGER_ASSETS[filename])
    response["Cache-Control"] = "public, max-age=3600"
    return response


urlpatterns = [
    path("api/schema/", SpectacularAPIView.as_view(), name="api-schema"),
    path("docs/", SpectacularSwaggerView.as_view(url_name="api-schema"), name="api-docs"),
    path("static/drf_spectacular_sidecar/swagger-ui-dist/<str:filename>", swagger_asset, name="swagger-asset"),
    path("api/auth/csrf/", api.CsrfView.as_view(), name="api-csrf"),
    path("api/auth/login/", api.LoginView.as_view(), name="api-login"),
    path("api/auth/logout/", api.LogoutView.as_view(), name="api-logout"),
    path("api/auth/me/", api.MeView.as_view(), name="api-me"),
    path("api/reports/sales/csv/", api.ReportCsvView.as_view(), name="api-sales-csv"),
    path("api/audit/", api.AuditView.as_view(), name="api-audit"),
    path("api/reports/sales/", api.ReportView.as_view(), name="api-sales-report"),
    path("api/history/", api.HistoryView.as_view(), name="api-history"),
    path("api/history/<int:order_id>/", api.HistoryDetailView.as_view(), name="api-history-detail"),
    path("api/kitchen/batches/<int:order_id>/<int:batch_no>/ticket/", api.TicketView.as_view(), name="api-ticket"),
    path("api/pos/waiters/", api.PosWaitersView.as_view(), name="api-pos-waiters"),
    path("api/employees/", api.StaffListView.as_view(), name="api-employees"),
    path("api/employees/<int:employee_id>/", api.StaffDetailView.as_view(), name="api-employee"),
    path("api/employees/<int:employee_id>/pin/", api.StaffPinView.as_view(), name="api-employee-pin"),
    path("api/menu/", api.MenuView.as_view(), name="api-menu"),
    path("api/menu/items/<int:object_id>/availability/",
         api.AvailabilityView.as_view(model=api.MenuItem), name="api-items-availability"),
    path("api/menu/variants/<int:object_id>/availability/",
         api.AvailabilityView.as_view(model=api.MenuVariant), name="api-variants-availability"),
    path("api/menu/modifiers/<int:object_id>/availability/",
         api.AvailabilityView.as_view(model=api.ItemModifier), name="api-modifiers-availability"),
    path("api/menu/categories/", api.category_create, name="api-category-create"),
    path("api/menu/categories/<int:object_id>/", api.category_detail, name="api-category-detail"),
    path("api/menu/items/", api.item_create, name="api-item-create"),
    path("api/menu/items/<int:object_id>/", api.item_detail, name="api-item-detail"),
    path("api/menu/variants/", api.variant_create, name="api-variant-create"),
    path("api/menu/variants/<int:object_id>/", api.variant_detail, name="api-variant-detail"),
    path("api/menu/groups/", api.group_create, name="api-group-create"),
    path("api/menu/groups/<int:object_id>/", api.group_detail, name="api-group-detail"),
    path("api/menu/modifiers/", api.option_create, name="api-option-create"),
    path("api/menu/modifiers/<int:object_id>/", api.option_detail, name="api-option-detail"),
    path("api/floor/", api.FloorView.as_view(), name="api-floor"),
    path("api/orders/", api.OpenTableView.as_view(), name="api-open-table"),
    path("api/orders/<int:order_id>/", api.OrderView.as_view(), name="api-order"),
    path("api/orders/<int:order_id>/lines/", api.AddLineView.as_view(), name="api-add-line"),
    path("api/orders/<int:order_id>/lines/<int:line_no>/", api.LineView.as_view(), name="api-line"),
    path("api/orders/<int:order_id>/lines/<int:line_no>/cancel/", api.CancelLineView.as_view(), name="api-cancel-line"),
    path("api/orders/<int:order_id>/lines/<int:line_no>/replace/", api.ReplaceLineView.as_view(), name="api-replace-line"),
    path("api/orders/<int:order_id>/guests/", api.GuestsView.as_view(), name="api-guests"),
    path("api/orders/<int:order_id>/guests/<int:guest_no>/", api.GuestView.as_view(), name="api-guest"),
    path("api/orders/<int:order_id>/cancel/", api.CancelOrderView.as_view(), name="api-cancel-order"),
    path("api/orders/<int:order_id>/discount/", api.DiscountView.as_view(), name="api-discount"),
    path("api/orders/<int:order_id>/move/", api.MoveOrderView.as_view(), name="api-move-order"),
    path("api/orders/<int:order_id>/responsible/", api.ResponsibleView.as_view(), name="api-responsible"),
    path("api/orders/<int:order_id>/batches/", api.SendBatchView.as_view(), name="api-send-batch"),
    path("api/orders/<int:order_id>/courses/<int:course_no>/release/", api.CourseView.as_view(), name="api-course"),
    path("api/orders/<int:order_id>/lines/<int:line_no>/ready/", api.ReadyView.as_view(), name="api-ready"),
    path("api/orders/<int:order_id>/lines/<int:line_no>/serve/", api.ServeView.as_view(), name="api-serve"),
    path("api/orders/<int:order_id>/bill/", api.BillView.as_view(), name="api-bill"),
    path("api/orders/<int:order_id>/bill/cancel/", api.CancelBillView.as_view(), name="api-cancel-bill"),
    path("api/orders/<int:order_id>/payment/", api.PaymentView.as_view(), name="api-payment"),
    path("api/orders/<int:order_id>/sale/", api.SaleView.as_view(), name="api-sale"),
    path("api/orders/<int:order_id>/batches/<int:batch_no>/ready/", api.BatchReadyView.as_view(),
         name="api-batch-ready"),
    path("api/kitchen/batches/", api.KitchenView.as_view(), name="api-kitchen"),
]
