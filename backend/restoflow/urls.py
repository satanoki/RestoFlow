from django.urls import include, path
from rest_framework.routers import DefaultRouter

from pos import views

router = DefaultRouter()
router.register("categories", views.CategoryView)
router.register("dishes", views.DishView)
router.register("employees", views.EmployeeView)
router.register("tables", views.TableView, basename="table")
router.register("orders", views.OrderView, basename="order")

urlpatterns = [
    path("api/session/", views.session),
    path("api/logout/", views.sign_out),
    path("api/report/", views.report),
    path("api/", include(router.urls)),
]
