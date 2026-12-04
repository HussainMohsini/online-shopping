"""Cart operations. Stock checks here are advisory; checkout is authoritative."""

from django.db import transaction

from products.models import Product

from .models import Cart, CartItem


class CartError(Exception):
    """A cart operation was rejected; the message is safe to show to users."""


def get_cart(user):
    cart, _ = Cart.objects.get_or_create(user=user)
    return cart


def _check_available(product, quantity):
    if not (product.is_active and product.category.is_active):
        raise CartError("This product is no longer available.")
    if product.stock <= 0:
        raise CartError(f"{product.name} is out of stock.")
    if quantity > product.stock:
        raise CartError(f"Only {product.stock} of {product.name} available.")


@transaction.atomic
def add_item(user, product_id, quantity):
    if quantity < 1:
        raise CartError("Quantity must be at least 1.")
    try:
        product = Product.objects.select_related("category").get(pk=product_id)
    except Product.DoesNotExist:
        raise CartError("This product is no longer available.") from None
    cart = get_cart(user)
    item = CartItem.objects.select_for_update().filter(cart=cart, product=product).first()
    new_quantity = quantity + (item.quantity if item else 0)
    _check_available(product, new_quantity)
    if item:
        item.quantity = new_quantity
        item.save(update_fields=["quantity", "updated_at"])
    else:
        item = CartItem.objects.create(cart=cart, product=product, quantity=quantity)
    return item


@transaction.atomic
def set_quantity(user, item_id, quantity):
    if quantity < 1:
        raise CartError("Quantity must be at least 1. Use remove to delete an item.")
    item = (
        CartItem.objects.select_for_update()
        .select_related("product__category")
        .filter(pk=item_id, cart__user=user)
        .first()
    )
    if item is None:
        raise CartError("That item is not in your cart.")
    _check_available(item.product, quantity)
    item.quantity = quantity
    item.save(update_fields=["quantity", "updated_at"])
    return item


@transaction.atomic
def remove_item(user, item_id):
    deleted, _ = CartItem.objects.filter(pk=item_id, cart__user=user).delete()
    if not deleted:
        raise CartError("That item is not in your cart.")
