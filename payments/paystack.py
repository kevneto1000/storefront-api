import requests
from django.conf import settings

BASE_URL = "https://api.paystack.co"
TIMEOUT = 15


class PaystackError(Exception):
    pass


def _headers():
    return {
        "Authorization": f"Bearer {settings.PAYSTACK_SECRET_KEY}",
        "Content-Type": "application/json",
    }


def _request(method, path, **kwargs):
    try:
        response = requests.request(
            method, f"{BASE_URL}{path}", headers=_headers(), timeout=TIMEOUT, **kwargs
        )
        body = response.json()
    except (requests.RequestException, ValueError) as exc:
        raise PaystackError("Could not reach Paystack.") from exc

    if response.status_code != 200 or not body.get("status"):
        raise PaystackError(body.get("message", "Paystack rejected the request."))
    return body["data"]


def initialize_transaction(email, amount_kobo, reference, callback_url=""):
    payload = {"email": email, "amount": amount_kobo, "reference": reference}
    if callback_url:
        payload["callback_url"] = callback_url
    return _request("POST", "/transaction/initialize", json=payload)


def verify_transaction(reference):
    return _request("GET", f"/transaction/verify/{reference}")