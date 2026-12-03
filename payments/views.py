import hashlib
import hmac
import json

from django.conf import settings
from django.utils import timezone
from rest_framework import serializers, status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from store.models import Order

from .models import Payment, WebhookEvent
from .paystack import PaystackError
from .services import confirm_payment, start_payment


class InitializeSerializer(serializers.Serializer):
    order_id = serializers.IntegerField()


class InitializePaymentView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = InitializeSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        order = Order.objects.filter(
            id=serializer.validated_data["order_id"], user=request.user
        ).first()
        if order is None:
            return Response({"error": "Order not found."}, status=status.HTTP_404_NOT_FOUND)
        if order.status != Order.Status.PENDING:
            return Response({"error": "Order is not payable."}, status=status.HTTP_400_BAD_REQUEST)
        if order.total_kobo <= 0:
            return Response({"error": "Order total is invalid."}, status=status.HTTP_400_BAD_REQUEST)

        try:
            payment = start_payment(order, request.user.email, settings.PAYSTACK_CALLBACK_URL)
        except PaystackError as exc:
            return Response({"error": str(exc)}, status=status.HTTP_502_BAD_GATEWAY)

        return Response(
            {"reference": payment.reference, "authorization_url": payment.authorization_url},
            status=status.HTTP_201_CREATED,
        )


class VerifyPaymentView(APIView):
    # Paystack sends the customer's browser here, without our JWT
    permission_classes = [AllowAny]

    def get(self, request):
        reference = request.query_params.get("reference") or request.query_params.get("trxref")
        if not reference:
            return Response({"error": "reference is required."}, status=status.HTTP_400_BAD_REQUEST)

        try:
            payment = confirm_payment(reference)
        except Payment.DoesNotExist:
            return Response({"error": "Unknown reference."}, status=status.HTTP_404_NOT_FOUND)
        except PaystackError as exc:
            return Response({"error": str(exc)}, status=status.HTTP_502_BAD_GATEWAY)

        return Response(
            {
                "reference": payment.reference,
                "payment_status": payment.status,
                "order_status": payment.order.status,
            }
        )

class PaystackWebhookView(APIView):
    authentication_classes = []   # Paystack has no JWT; the signature is the credential
    permission_classes = [AllowAny]

    def post(self, request):
        secret = settings.PAYSTACK_SECRET_KEY
        if not secret:
            # An empty key would let anyone forge a valid signature
            return Response({"error": "Not configured."}, status=status.HTTP_503_SERVICE_UNAVAILABLE)

        raw_body = request.body  # read BEFORE touching request.data
        signature = request.headers.get("x-paystack-signature", "")
        expected = hmac.new(secret.encode(), raw_body, hashlib.sha512).hexdigest()

        if not hmac.compare_digest(expected, signature):
            return Response(status=status.HTTP_401_UNAUTHORIZED)

        try:
            event = json.loads(raw_body)
        except ValueError:
            return Response(status=status.HTTP_400_BAD_REQUEST)

        event_type = event.get("event", "")
        data = event.get("data") or {}
        key = f"{event_type}:{data.get('id') or data.get('reference')}"

        record, created = WebhookEvent.objects.get_or_create(
            key=key, defaults={"event_type": event_type, "payload": event}
        )
        if not created and record.processed_at:
            return Response({"status": "duplicate"})

        if event_type == "charge.success" and data.get("reference"):
            try:
                confirm_payment(data["reference"])
            except Payment.DoesNotExist:
                pass  # not one of ours; acknowledge so Paystack stops retrying
            except PaystackError:
                # Ask Paystack to deliver this event again later
                return Response(status=status.HTTP_503_SERVICE_UNAVAILABLE)

        record.processed_at = timezone.now()
        record.save(update_fields=["processed_at"])
        return Response({"status": "ok"})

