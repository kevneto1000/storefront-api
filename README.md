# Storefront API

A Django REST API for a small online store: customers browse products, place orders, and pay through Paystack. The focus is on the parts of a payment system that are easy to get wrong: stock safety under concurrent orders, exact money handling, and payment confirmation that can't be forged or double-processed.

**Live demo:** _coming soon_

> Uses Paystack **test mode**, so no real money is involved.

## Features
- User registration and JWT login, with password validation
- Product catalogue (browse is public)
- Order creation that reduces stock safely, all-or-nothing
- Paystack payment initialisation, verification, and webhook handling
- Users can only see and pay for their own orders
- Automated test suite with Paystack mocked

## Tech stack
Python, Django 6, Django REST Framework, SimpleJWT, Paystack API, SQLite (PostgreSQL in deployment)

## Payment flow
1. The customer creates an order (stock is reserved).
2. `POST /api/payments/initialize/` creates a `Payment` record and returns a Paystack checkout URL.
3. The customer pays on Paystack.
4. Our server learns the result in two ways: the customer's redirect to `/api/payments/verify/`, and Paystack's webhook to `/api/payments/webhook/`.
5. In both cases, the server asks Paystack for the real transaction status, checks the amount and currency, and only then marks the order paid.

## Design decisions
- **Money is stored as integers in kobo,** never decimals, so there are no rounding errors, and it matches Paystack's smallest-unit format.
- **Order items snapshot the price,** so changing a product's price later never alters past orders.
- **Stock is decremented with a single conditional update** (`UPDATE ... WHERE stock >= quantity`) inside a database transaction, so two buyers can't claim the last item. If any item fails, the whole order rolls back.
- **Products are locked in a consistent order** to avoid deadlocks between concurrent orders.
- **Webhooks are verified** with HMAC-SHA512 over the raw request body (compared in constant time), and the event is confirmed with Paystack before anything is fulfilled.
- **Payment confirmation is idempotent.** Each webhook event is recorded once, status changes use conditional updates, and a database constraint allows only one successful payment per order.
- **Products with orders can't be deleted** (`PROTECT`); inactive products are hidden instead.

## Getting started

```bash
git clone https://github.com/kevneto1000/storefront-api.git
cd storefront-api
python -m venv env
source env/Scripts/activate      # Windows Git Bash; use env\Scripts\Activate.ps1 in PowerShell
pip install -r requirements.txt
cp .env.example .env             # then fill in the values
python manage.py migrate
python manage.py createsuperuser
python manage.py runserver
```

Add products through the admin at `/admin/`.

### Environment variables
| Name | Description |
|---|---|
| `SECRET_KEY` | Django secret key |
| `DEBUG` | `True` for local development |
| `PAYSTACK_SECRET_KEY` | Paystack **test** secret key (`sk_test_...`) |
| `PAYSTACK_CALLBACK_URL` | Where Paystack redirects the customer, e.g. `http://127.0.0.1:8000/api/payments/verify/` |
| `DATABASE_URL` | Optional; defaults to SQLite |

## API overview
| Method | Endpoint | Description |
|---|---|---|
| POST | `/api/users/register/` | Create an account |
| POST | `/api/auth/login/` | Get access and refresh tokens |
| POST | `/api/auth/refresh/` | Refresh the access token |
| GET | `/api/products/` | List active products |
| POST | `/api/orders/` | Create an order: `{"items": [{"product_id": 1, "quantity": 2}]}` |
| GET | `/api/orders/` | List your orders |
| POST | `/api/payments/initialize/` | Start a payment: `{"order_id": 1}` |
| GET | `/api/payments/verify/?reference=...` | Confirm a payment with Paystack |
| POST | `/api/payments/webhook/` | Paystack webhook (signature required) |

Authenticated requests use the header `Authorization: Bearer <access token>`.

## Testing

```bash
python manage.py test
```

The suite covers order totals, stock rollback, price snapshots, ownership rules, payment initialisation, amount checks, duplicate webhooks, bad signatures, and forged success events.

To try the webhook locally with a correctly signed request:

```bash
python scripts/send_webhook.py <reference> <amount_kobo>
```

## Known limitations
- Unpaid orders keep their stock reserved until cancelled (an automatic expiry job is planned).
- No refunds yet.
- Test mode only.

## Roadmap
- [x] Orders with stock-safe creation
- [x] Paystack initialise, verify, and webhook
- [x] Automated tests
- [ ] Deployed demo
- [ ] Cancel unpaid orders and return stock
- [ ] Refunds
- [ ] Docker

## Author
Nduka Kevin · https://kevin-portfolio-new.vercel.app/ · https://www.linkedin.com/in/kevin-nduka-0901161b2/