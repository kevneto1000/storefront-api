import hashlib
import hmac
import json
from unittest.mock import patch

from django.test import override_settings
from rest_framework.test import APITestCase

from store.models import Order, Product
from store.services import create_order
from users.models import User

from .models import Payment, WebhookEvent
from .paystack import PaystackError

SECRET = "sk_test_unit"


def sign(body):
    return hmac.new(SECRET.encode(), body, hashlib.sha512).hexdigest()


@override_settings(PAYSTACK_SECRET_KEY=SECRET, PAYSTACK_CALLBACK_URL="")
class PaymentFlowTests(APITestCase):
    def setUp(self):
        self.user = User.objects.create_user("kevin", "kevin@example.com", "pass12345")
        self.other = User.objects.create_user("ada", "ada@example.com", "pass12345")
        self.product = Product.objects.create(name="Jollof", price_kobo=150000, stock=5)
        self.order = create_order(
            self.user, [{"product_id": self.product.id, "quantity": 2}]
        )  # total: 300000 kobo

    def make_payment(self):
        return Payment.objects.create(
            order=self.order, reference="ref-test-1", amount_kobo=self.order.total_kobo
        )

    def post_webhook(self, event, signature=None):
        body = json.dumps(event).encode()
        return self.client.post(
            "/api/payments/webhook/",
            data=body,
            content_type="application/json",
            HTTP_X_PAYSTACK_SIGNATURE=sign(body) if signature is None else signature,
        )

    def charge_success_event(self):
        return {
            "event": "charge.success",
            "data": {"id": 987, "reference": "ref-test-1", "amount": 300000,
                     "currency": "NGN", "status": "success"},
        }

    # --- initialize ---

    @patch("payments.services.paystack.initialize_transaction")
    def test_initialize_returns_authorization_url(self, mock_init):
        mock_init.return_value = {"authorization_url": "https://paystack.test/pay"}
        self.client.force_authenticate(self.user)

        response = self.client.post(
            "/api/payments/initialize/", {"order_id": self.order.id}, format="json"
        )

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data["authorization_url"], "https://paystack.test/pay")
        self.assertEqual(Payment.objects.get().amount_kobo, 300000)
        self.assertEqual(mock_init.call_args.kwargs["amount_kobo"], 300000)

    def test_cannot_initialize_someone_elses_order(self):
        self.client.force_authenticate(self.other)
        response = self.client.post(
            "/api/payments/initialize/", {"order_id": self.order.id}, format="json"
        )
        self.assertEqual(response.status_code, 404)

    def test_cannot_initialize_an_already_paid_order(self):
        Order.objects.filter(pk=self.order.pk).update(status=Order.Status.PAID)
        self.client.force_authenticate(self.user)
        response = self.client.post(
            "/api/payments/initialize/", {"order_id": self.order.id}, format="json"
        )
        self.assertEqual(response.status_code, 400)

    @patch(
        "payments.services.paystack.initialize_transaction",
        side_effect=PaystackError("down"),
    )
    def test_paystack_outage_returns_502_and_marks_payment_failed(self, _mock):
        self.client.force_authenticate(self.user)
        response = self.client.post(
            "/api/payments/initialize/", {"order_id": self.order.id}, format="json"
        )
        self.assertEqual(response.status_code, 502)
        self.assertEqual(Payment.objects.get().status, Payment.Status.FAILED)

    # --- verify ---

    @patch("payments.services.paystack.verify_transaction")
    def test_verify_success_marks_order_paid(self, mock_verify):
        payment = self.make_payment()
        mock_verify.return_value = {"status": "success", "amount": 300000, "currency": "NGN"}

        response = self.client.get(f"/api/payments/verify/?reference={payment.reference}")

        self.assertEqual(response.status_code, 200)
        payment.refresh_from_db()
        self.order.refresh_from_db()
        self.assertEqual(payment.status, Payment.Status.SUCCESS)
        self.assertEqual(self.order.status, Order.Status.PAID)

    @patch("payments.services.paystack.verify_transaction")
    def test_verify_rejects_wrong_amount(self, mock_verify):
        payment = self.make_payment()
        mock_verify.return_value = {"status": "success", "amount": 100, "currency": "NGN"}

        self.client.get(f"/api/payments/verify/?reference={payment.reference}")

        payment.refresh_from_db()
        self.order.refresh_from_db()
        self.assertEqual(payment.status, Payment.Status.FAILED)
        self.assertEqual(self.order.status, Order.Status.PENDING)

    @patch("payments.services.paystack.verify_transaction")
    def test_verify_twice_changes_nothing(self, mock_verify):
        payment = self.make_payment()
        mock_verify.return_value = {"status": "success", "amount": 300000, "currency": "NGN"}
        url = f"/api/payments/verify/?reference={payment.reference}"

        self.client.get(url)
        response = self.client.get(url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(Payment.objects.filter(status=Payment.Status.SUCCESS).count(), 1)

    # --- webhook ---

    def test_webhook_rejects_bad_signature(self):
        self.make_payment()
        response = self.post_webhook(self.charge_success_event(), signature="wrong")
        self.assertEqual(response.status_code, 401)
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, Order.Status.PENDING)

    @patch("payments.services.paystack.verify_transaction")
    def test_webhook_marks_order_paid(self, mock_verify):
        self.make_payment()
        mock_verify.return_value = {"status": "success", "amount": 300000, "currency": "NGN"}

        response = self.post_webhook(self.charge_success_event())

        self.assertEqual(response.status_code, 200)
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, Order.Status.PAID)

    @patch("payments.services.paystack.verify_transaction")
    def test_duplicate_webhook_is_ignored(self, mock_verify):
        self.make_payment()
        mock_verify.return_value = {"status": "success", "amount": 300000, "currency": "NGN"}

        self.post_webhook(self.charge_success_event())
        response = self.post_webhook(self.charge_success_event())

        self.assertEqual(response.data["status"], "duplicate")
        self.assertEqual(WebhookEvent.objects.count(), 1)
        self.assertEqual(Payment.objects.filter(status=Payment.Status.SUCCESS).count(), 1)

    @patch("payments.services.paystack.verify_transaction")
    def test_forged_success_event_does_not_pay_the_order(self, mock_verify):
        self.make_payment()
        # Valid signature, but Paystack says the customer never paid
        mock_verify.return_value = {"status": "abandoned", "amount": 0, "currency": "NGN"}

        self.post_webhook(self.charge_success_event())

        self.order.refresh_from_db()
        self.assertEqual(self.order.status, Order.Status.PENDING)