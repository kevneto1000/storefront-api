# payments/urls.py
from django.urls import path

from .views import InitializePaymentView, VerifyPaymentView, PaystackWebhookView

urlpatterns = [
    path("initialize/", InitializePaymentView.as_view()),
    path("verify/", VerifyPaymentView.as_view()),
    path("webhook/", PaystackWebhookView.as_view()),
]