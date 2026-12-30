from django.urls import path

from . import views

app_name = "orders_admin"

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("list/", views.order_list, name="list"),
    path("<int:pk>/", views.order_detail, name="detail"),
    path("<int:pk>/status/", views.update_order_status, name="status_update"),
]
