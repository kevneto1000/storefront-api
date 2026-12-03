import hashlib
import hmac
import json
import os
import sys

import requests
from dotenv import load_dotenv

load_dotenv()
secret = os.environ["PAYSTACK_SECRET_KEY"].encode()
reference, amount = sys.argv[1], int(sys.argv[2])
url = sys.argv[3] if len(sys.argv) > 3 else "http://127.0.0.1:8000/api/payments/webhook/"

body = json.dumps(
    {
        "event": "charge.success",
        "data": {"id": 123456789, "reference": reference, "status": "success",
                 "amount": amount, "currency": "NGN"},
    }
).encode()

signature = hmac.new(secret, body, hashlib.sha512).hexdigest()
response = requests.post(
    url, data=body, timeout=15,
    headers={"x-paystack-signature": signature, "Content-Type": "application/json"},
)
print(response.status_code, response.text)