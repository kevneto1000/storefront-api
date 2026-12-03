import uuid

from django.db import transaction
from django.utils import timezone

from store.models import Order

from . import paystack
from .models import Payment


def start_payment(order, email, callback_url=""):
    reference = f"ord{order.id}-{uuid.uuid4().hex[:12]}"
    payment = Payment.objects.create(
        order=order, reference=reference, amount_kobo=order.total_kobo
    )
    try:
        data = paystack.initialize_transaction(
            email=email,
            amount_kobo=payment.amount_kobo,
            reference=reference,
            callback_url=callback_url,
        )
    except paystack.PaystackError:
        payment.status = Payment.Status.FAILED
        payment.save(update_fields=["status"])
        raise

    payment.authorization_url = data["authorization_url"]
    payment.save(update_fields=["authorization_url"])
    return payment


def confirm_payment(reference):
    """Ask Paystack what really happened, then update our records.
    Safe to call many times for the same reference."""
    payment = Payment.objects.select_related("order").get(reference=reference)
    data = paystack.verify_transaction(reference)
    result = data.get("status")

    if result == "failed":
        Payment.objects.filter(
            pk=payment.pk, status=Payment.Status.INITIALIZED
        ).update(status=Payment.Status.FAILED)

    elif result == "success":
        # Never trust a "success" without checking the amount and currency
        if data.get("amount") != payment.amount_kobo or data.get("currency") != "NGN":
            Payment.objects.filter(
                pk=payment.pk, status=Payment.Status.INITIALIZED
            ).update(status=Payment.Status.FAILED)
        else:
            now = timezone.now()
            with transaction.atomic():
                updated = (
                    Payment.objects.filter(pk=payment.pk)
                    .exclude(status=Payment.Status.SUCCESS)
                    .update(status=Payment.Status.SUCCESS, paid_at=now)
                )
                if updated:
                    Order.objects.filter(
                        pk=payment.order_id, status=Order.Status.PENDING
                    ).update(status=Order.Status.PAID, paid_at=now)

    payment.refresh_from_db()
    payment.order.refresh_from_db()
    return payment