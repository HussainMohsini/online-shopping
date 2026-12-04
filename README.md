<img src="assets/icon.svg" width="64" height="64" alt="">

# Bahar Sahrab Online Shopping (Django + FSM)

A server-rendered online shop built with Python, Django, HTML, CSS and a little vanilla JavaScript.
No React/Node/other frameworks. Order processing is driven by a finite state machine enforced in the backend.

> **Payments are simulated.** No payment provider is integrated. Simulated payments and refunds are labelled as such
> in the UI and database (`is_simulated`), never move money, and no card data is collected or stored.
> See [Going to production](#going-to-production).

## Contents

- [Quick start](#quick-start)
- [MySQL setup](#mysql-setup)
- [Commands](#commands)
- [Roles and access](#roles-and-access)
- [The order FSM](#the-order-fsm)
- [Payments and refunds](#payments-and-refunds)
- [Architecture](#architecture)
- [Security notes](#security-notes)
- [Going to production](#going-to-production)
- [Known limitations](#known-limitations)

## Quick start

Requires Python 3.12+ (developed and tested on 3.14) and a virtual environment.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

cp .env.example .env          # DJANGO_DEBUG=1 for local development
python manage.py migrate      # also seeds ~100 active catalogue products (idempotent)
python manage.py seed_demo    # optional: demo_admin / demo_customer (prints random passwords)
python manage.py seed_catalog # optional: enlarge to 1200 products with photos (idempotent)
python manage.py runserver
```

Open http://127.0.0.1:8000/. Storefront at `/`, products at `/products/`, administrator dashboard at `/manage/`, Django Admin at `/admin/`.

`migrate` runs an idempotent default catalogue seed (`SEED_DEFAULT_PRODUCT_COUNT`, default 100): existing SKUs are never deleted or overwritten (price/stock/name stay as the administrator left them). Set `SEED_DEFAULT_PRODUCTS_ON_MIGRATE=0` to disable. Re-run or enlarge anytime with `python manage.py seed_catalog --count N`.

To create your own administrator: `python manage.py createsuperuser`.
Staff who are not superusers must be added to the **Administrators** group (created by `migrate`).

## MySQL setup

SQLite is the default. To store everything (orders, payments, refunds, status history, customers, products) in MySQL
8.0.11+ (or MariaDB 10.5+) instead, follow the steps below. Django 5.2 refuses to connect to older servers
(`NotSupportedError: MariaDB 10.5 or later is required`), which includes the MariaDB 10.4 that XAMPP for Windows
bundles, so run `SELECT VERSION();` first. You never create tables by hand: `migrate` creates them all.

1. Install the server and the client headers needed to build the Python driver (Debian/Ubuntu shown):

   ```bash
   sudo apt install mysql-server libmysqlclient-dev pkgconf build-essential python3-dev
   sudo systemctl enable --now mysql
   pip install -r requirements-mysql.txt
   ```

2. Create the database and a dedicated user (not root). Pick your own password:

   ```bash
   sudo mysql
   ```

   ```sql
   CREATE DATABASE shop CHARACTER SET utf8mb4;
   CREATE USER 'shop'@'localhost' IDENTIFIED BY 'choose-a-strong-password';
   GRANT ALL PRIVILEGES ON shop.* TO 'shop'@'localhost';
   -- only needed to run `manage.py test` (Django creates and drops test_shop):
   GRANT ALL PRIVILEGES ON `test\_shop`.* TO 'shop'@'localhost';
   FLUSH PRIVILEGES;
   ```

3. Point the app at it in `.env` (never commit that file):

   ```
   DATABASE_ENGINE=mysql
   MYSQL_DATABASE=shop
   MYSQL_USER=shop
   MYSQL_PASSWORD=choose-a-strong-password
   MYSQL_HOST=127.0.0.1
   MYSQL_PORT=3306
   ```

4. Create the tables and load data: `python manage.py migrate`, then `seed_demo` / `seed_catalog` (or
   `createsuperuser`). Remove the `DATABASE_ENGINE` line to go back to SQLite.

Inspect the data any time:

```bash
mysql -u shop -p -h 127.0.0.1 shop
```

```sql
SELECT number, state, total_amount FROM orders_order;
SELECT transaction_reference, method, amount, status FROM payments_payment;   -- payments ("card" in simulation)
SELECT status, amount, reason FROM payments_refund;
SELECT from_state, event, to_state, created_at FROM orders_orderstatushistory;  -- deliver / cancel / confirm audit trail
```

Notes: the app tables are `orders_order`, `orders_orderitem`, `orders_orderstatushistory`, `orders_rejectedtransition`,
`payments_payment`, `payments_refund`, plus `products_*`, `cart_*`, `auth_user`, `accounts_profile`. No card numbers
are ever stored (payments are simulated). MySQL has no conditional unique indexes, so "one settled payment per order"
and "one active refund per payment" are enforced with database-generated unique key columns
(`payments_payment.settled_order_key`, `payments_refund.active_payment_key`); do not edit those columns. The
full test suite passes on MySQL 8.4, MariaDB 10.11 and 11.8, and SQLite. To back up: `mysqldump -u shop -p shop > shop.sql`.

## Commands

| Task | Command |
| --- | --- |
| Run dev server | `python manage.py runserver` |
| Apply migrations (also seeds default catalogue) | `python manage.py migrate` |
| Create migrations after model changes | `python manage.py makemigrations` |
| Run all tests | `python manage.py test` |
| Run one app / one module | `python manage.py test orders` / `python manage.py test orders.tests.test_fsm` |
| Lint / format | `pip install ruff && ruff check . && ruff format .` |
| Deployment config check | `DJANGO_DEBUG=0 ... python manage.py check --deploy` |
| Cancel expired unpaid orders | `python manage.py cancel_expired_orders [--hours N]` |
| Demo data (DEBUG only) | `python manage.py seed_demo` |
| Large catalogue | `python manage.py seed_catalog [--count N]` (max 1360; skips existing SKUs, adds photos to products without one) |
| Re-download photos | `python manage.py fetch_product_photos [--force]` (needs internet; set `WIKIMEDIA_USER_AGENT` with your contact email) |
| Photo links as CSV | `python manage.py export_product_photos --site http://host:port` |

Tests use a fast password hasher via `core.test_runner.ShopTestRunner` and a file-backed SQLite test database
(`test_db.sqlite3`, git-ignored) so the multi-threaded concurrency test can run.

## Roles and access

| | Customer | Administrator |
| --- | --- | --- |
| Identity | any registered, non-staff user | `is_staff` user (see below) |
| Browse, search, cart, checkout | yes | yes |
| View / cancel / refund-request **own** orders | yes (others' orders return 404) | n/a |
| Dashboard `/manage/`, Django Admin | no (403) | per permission |
| Login landing | storefront `/` | `/manage/` (unless `?next=` is safe) |

Administrators also get inventory, reports (CSV), store settings, activity logs, featured products, category images, delivery-address book for customers, and password reset via email (console backend in DEBUG). Order workflow stays the existing FSM (`PENDING_PAYMENT` → `PAID` → `CONFIRMED` → `DELIVERED` → `COMPLETED`, plus cancel/refund) — not a separate “shipped” status alphabet.

Administrator authorization uses Django's built-in permissions. The **Administrators** group (maintained by a
`post_migrate` hook in `accounts/signals.py`) grants add/change/view on products and categories, view/change on orders
and refunds, view on payments and audit logs, and view/change on users. It deliberately does **not** grant creating or
deleting orders, payments or refunds, so the FSM cannot be bypassed from Django Admin (order/payment/refund admin
screens are read-only). Superusers have everything. Dashboard views check both `is_staff` and the specific model
permission; services re-check permissions independently.

Customers never edit order state: `Order.state` is `editable=False`, no customer form contains it, and the only
customer-triggered transition is *cancel* (limited by policy, below).

## The order FSM

Implemented in `orders/fsm.py` (pure Python, no database) and applied by `orders/services.py`.

Input alphabet: `Σ = {order, payment, cancel, receive, confirm, refund}`

| State | Meaning |
| --- | --- |
| q0 `CART` | Shopping stage. **Not an order row**; the cart is a separate `Cart` model. |
| q1 `PENDING_PAYMENT` | Order created, awaiting payment |
| q2 `PAID` | Payment verified server-side |
| q3 `CONFIRMED` | Confirmed by an administrator |
| q4 `DELIVERED` | Delivery recorded by an administrator |
| q5 `COMPLETED` | Final |
| q6 `CANCELLED` | Cancelled (may still be owed a refund) |
| q7 `REFUNDED` | Final; only after a refund has been verified |

```mermaid
stateDiagram-v2
    [*] --> CART
    CART --> PENDING_PAYMENT: order
    PENDING_PAYMENT --> PAID: payment
    PENDING_PAYMENT --> CANCELLED: cancel
    PAID --> CONFIRMED: confirm
    PAID --> CANCELLED: cancel
    CONFIRMED --> DELIVERED: receive
    CONFIRMED --> CANCELLED: cancel
    DELIVERED --> COMPLETED: confirm
    CANCELLED --> REFUNDED: refund
    COMPLETED --> [*]
    REFUNDED --> [*]
```

**Assumption to verify:** the brief lists the nine transitions but the state-transition diagram was not available to
me, so the input letters for `CONFIRMED → DELIVERED` and `DELIVERED → COMPLETED` are my reading (`receive` and
`confirm`; `confirm` is therefore valid in two states). If your diagram differs, edit the single `TRANSITIONS` table in
`orders/fsm.py`; the tests in `orders/tests/test_fsm.py` pin the table and will tell you what to update.

How it is enforced:

- Every state change goes through `orders.services.apply_transition`, which re-reads the order under a row lock,
  validates `(state, input)` against `TRANSITIONS`, runs guards, saves, and writes an `OrderStatusHistory` row.
- Guards: `payment` requires a successful verified payment; `refund` requires a successful refund. An order that was
  never paid therefore can never become `REFUNDED`.
- Invalid or unauthorised attempts raise `TransitionRejected`, are written to the `orders.fsm` log and to the
  `RejectedTransition` table (shown on the dashboard order page). Because the rejected block is rolled back, the audit
  row is written after the rollback by the `persist_rejections` decorator; call the public service functions outside an
  enclosing `atomic` block (views do).
- Administrator `confirm` / `receive` actions pass the state the page was rendered for (`expected_state`), so a
  double-click or stale page cannot advance an order two steps.

**Cancellation policy** (`orders/services.py`): customers may cancel in `PENDING_PAYMENT` and `PAID`. After an
administrator confirms (`CONFIRMED`), only an administrator may cancel (before delivery). Delivered and final orders
cannot be cancelled. Cancelling releases reserved stock. Cancelling a paid order automatically opens a refund request;
cancelling an unpaid order never does.

## Payments and refunds

- `Payment`: order, amount, method, transaction reference, status (`PENDING`, `SUCCESSFUL`, `FAILED`, `REFUNDED`),
  timestamps, `is_simulated`. A partial unique constraint allows at most one settled payment per order.
- `Refund`: own record and statuses (`REQUESTED`, `PROCESSING`, `SUCCESSFUL`, `FAILED`). A partial unique constraint
  allows only one live-or-successful refund per payment, so duplicate refunds are impossible at the database level.
- `payments.services.apply_payment_result` is the single idempotent entry point that moves an order to `PAID`;
  duplicate results are ignored. A payment that arrives after the order was cancelled is recorded, logged as a rejected
  `payment` input, and a refund is opened automatically.
- Refund flow: `REQUESTED → PROCESSING → SUCCESSFUL | FAILED` (administrator). Only on `SUCCESSFUL` is the payment
  marked `REFUNDED` and the order moved `CANCELLED → REFUNDED`. A failed refund can be retried by an administrator or
  re-requested by the customer.
- Simulated mode (`PAYMENT_SIMULATION_ENABLED`, default on only when `DJANGO_DEBUG=1`): the pay page has "simulate
  success / failure" buttons. When it is off and no real gateway exists, paying is refused. A browser-reported "success"
  is never trusted outside simulation mode.

## Architecture

```
config/      settings (env-driven), urls
core/        permissions helper, pagination, context processor, template filters, test runner/utils
accounts/    Profile, registration/login/profile views, Administrators group
products/    Category, Product, storefront views, filters, dashboard forms, catalog_seed (migrate auto-seed), seed_demo / seed_catalog / fetch_product_photos commands, photo helpers
cart/        persistent Cart/CartItem, cart services (advisory stock checks)
orders/      Order, OrderItem, OrderStatusHistory, RejectedTransition, fsm.py, services.py (checkout, FSM, cancel)
payments/    Payment, Refund, gateway abstraction (simulated), services.py
dashboard/   staff dashboard (stats, products, categories, orders, refunds, payments, customers)
templates/   base + components/ (field, form, messages, pagination, product card)
static/      css/app.css, js/app.js (progressive enhancement only), img/
```

Checkout (`orders.services.checkout`) runs in one transaction: locks the product rows, re-validates availability,
decrements stock with a conditional `UPDATE ... WHERE stock >= qty`, reads prices from the database (never the client),
creates the order with frozen item name/SKU/unit price, writes the first history row (`CART → PENDING_PAYMENT`) and
empties the cart. Locking protocol: always lock the order first, then payment/refund rows.

## Security notes

Password hashing and sessions via Django auth; CSRF on every state-changing view (logout is POST-only); server-side
validation; all queries via the ORM; object-level ownership checks (404 for others' orders); secure cookie, HSTS and SSL
redirect settings when `DJANGO_DEBUG` is off; secrets from environment (`DJANGO_SECRET_KEY` is mandatory outside
debug); product images restricted to jpg/png/webp/gif up to 2 MB and verified by Pillow (SVG rejected); custom
403/404/500 pages with no debug output in production; fsm/payment events logged.

## Going to production

1. Set `DJANGO_DEBUG=0`, a strong `DJANGO_SECRET_KEY`, `DJANGO_ALLOWED_HOSTS`, `DJANGO_CSRF_TRUSTED_ORIGINS`; set
   `DJANGO_BEHIND_PROXY=1` only behind a trusted TLS-terminating proxy. Run `python manage.py check --deploy`.
2. MySQL: see [MySQL setup](#mysql-setup) (`MYSQL_PASSWORD` is mandatory outside debug). PostgreSQL:
   `pip install -r requirements-postgres.txt`, set `DATABASE_ENGINE=postgresql` and `POSTGRES_*`.
3. `python manage.py collectstatic`; serve `STATIC_ROOT` and `MEDIA_ROOT` from the web server; run Django under
   gunicorn/uvicorn. Schedule `cancel_expired_orders` (cron/systemd timer).
4. **Payments:** with simulation off, customers cannot pay until a real gateway is integrated. Implement a class
   matching `payments/gateway.py` for your provider, create the `Payment` with the provider reference, and call
   `apply_payment_result` only from a server-side verification (provider API lookup or a signature-verified webhook),
   never from browser-supplied status. Refund calls should use an idempotency key derived from the refund id.

## Known limitations

Be aware of these before relying on the app:

- **No real payment gateway.** Only the simulated gateway exists; the real-provider integration path is documented but
  not implemented or tested.
- **FSM input letters for two edges are an assumption** (see above).
- **Returns/refunds after delivery are not possible.** The specified FSM has no edge from `DELIVERED`/`COMPLETED` to
  `CANCELLED`, so refunds exist only for cancelled, paid orders.
- **PostgreSQL is untested here.** The suite passes on SQLite (writers serialised with `BEGIN IMMEDIATE`), MySQL 8.4
  and MariaDB 10.11 / 11.8 (InnoDB); other MariaDB versions are untested. The `select_for_update` row locks only take
  effect on MySQL/MariaDB/PostgreSQL; the oversell guard (conditional stock `UPDATE`) is database-independent. Row
  locks never use `FOR UPDATE OF` because MariaDB does not support it.
- Not implemented: email notifications, login rate limiting/lockout, shipping/tax, password reset by email, multiple
  saved addresses, CSP header. Stock is reserved when an order is placed (not when added to cart).

## Currency, name and product photos

Prices are plain decimals shown as `1,250 AFN` (`SHOP_CURRENCY_CODE` changes the suffix; no conversion is done). The shop name comes from `SHOP_NAME` (default "Bahar Sahrab Online Shopping").

Product photos are real photographs from Wikimedia Commons (public domain, CC0, CC BY or CC BY-SA), pinned per product *type* in `products/data/photo_manifest.json` and stored in `products/photos/`. Products of the same type (different brand/colour variants) share one photo, so the photo is illustrative; product names, brands and stock are invented. Each product page shows the author, licence and a link to the source page (required by CC BY / CC BY-SA);  The page background (every page) and the photo on the right of the home page are two pictures of the Bahar Sarab Business Center (`static/img/bahar-sarab-front.webp` and `bahar-sarab-side.webp`), taken from a [4sough.com article](https://4sough.com/mag/kabul-bahar-sarab-commercial-center/) and credited in the footer. They are not under a free licence: get the owner's permission or replace the two files (and the `site` entry in `photo_manifest.json`) before publishing. Uploading an image for a product in the dashboard replaces the photo and clears its credit. Uploaded media is served by Django only when `DJANGO_DEBUG=1`; in production serve `MEDIA_ROOT` from the web server or object storage.
# online-shopping
