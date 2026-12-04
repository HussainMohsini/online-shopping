"""Shared factories for the test-suite."""

from decimal import Decimal
from itertools import count

from django.contrib.auth import get_user_model

from accounts.signals import ensure_administrators_group
from cart.models import Cart, CartItem
from orders import services as order_services
from payments import services as payment_services
from payments.models import Payment
from products.models import Category, Product

User = get_user_model()
PASSWORD = "S3cure-pass-for-tests!"
_seq = count(1)

ADDRESS = {
    "recipient_name": "Alice Example",
    "phone": "+1 555 123 4567",
    "address_line1": "1 Main Street",
    "address_line2": "",
    "city": "Springfield",
    "region": "IL",
    "postal_code": "62701",
    "country": "USA",
}


def make_user(username=None, **extra):
    n = next(_seq)
    username = username or f"user{n}"
    extra.setdefault("email", f"{username}@example.com")
    return User.objects.create_user(username=username, password=PASSWORD, **extra)


def make_admin(username=None, superuser=False):
    """An Administrator: staff in the "Administrators" group (or a superuser)."""
    user = make_user(username or f"admin{next(_seq)}", is_staff=True)
    if superuser:
        user.is_superuser = True
        user.save()
    else:
        user.groups.add(ensure_administrators_group())
    return User.objects.get(pk=user.pk)  # drop cached permissions


def make_category(name=None, **extra):
    return Category.objects.create(name=name or f"Category {next(_seq)}", **extra)


def make_product(price="10.00", stock=10, category=None, **extra):
    n = next(_seq)
    return Product.objects.create(
        name=extra.pop("name", f"Product {n}"),
        sku=extra.pop("sku", f"SKU-{n}"),
        category=category or make_category(),
        price=Decimal(price),
        stock=stock,
        **extra,
    )


def put_in_cart(user, product, quantity=1):
    cart, _ = Cart.objects.get_or_create(user=user)
    return CartItem.objects.create(cart=cart, product=product, quantity=quantity)


def make_order(user=None, product=None, quantity=1, price="10.00", stock=10):
    """Place an order through the real checkout service."""
    user = user or make_user()
    product = product or make_product(price=price, stock=stock)
    put_in_cart(user, product, quantity)
    return order_services.checkout(user, ADDRESS)


def pay(order, user=None):
    """Pay through the simulated gateway (verified server-side)."""
    return payment_services.simulate_payment(
        order,
        user=user or order.user,
        method=Payment.Method.SIMULATED_CARD,
        simulate_success=True,
    )
