from django.urls import path
from . import views

app_name = "orders"

urlpatterns = [
    path("", views.my_orders, name="my_orders"),
    path("track/<uuid:tracking_token>/", views.track_order, name="track"),
    path("track/<uuid:tracking_token>/pay-test/", views.pay_test_order, name="pay_test"),
]
