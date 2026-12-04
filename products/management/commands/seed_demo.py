import secrets
from decimal import Decimal

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from accounts.signals import ensure_administrators_group
from products import photos
from products.models import Category, Product

User = get_user_model()

CATALOGUE = {
    "Electronics": [
        ("EL-1001", "Wireless Headphones", "4200", 25, "Wireless Headphones"),
        ("EL-1002", "USB-C Charger 65W", "2400", 40, "Wall Charger"),
        ("EL-1003", "Portable Speaker", "3100", 3, "Bluetooth Speaker"),
    ],
    "Home & Kitchen": [
        ("HK-2001", "Ceramic Mug Set", "1300", 60, "Dinner Set"),
        ("HK-2002", "Stainless Water Bottle", "1600", 35, "Thermos Flask"),
    ],
    "Books": [
        ("BK-3001", "Learning Python", "2800", 15, "School Textbook"),
        ("BK-3002", "Django for Professionals", "2900", 0, "School Textbook"),
    ],
}


class Command(BaseCommand):
    help = (
        "Create demo categories, products and two demo accounts (development "
        "only; refuses to run when DJANGO_DEBUG is off)."
    )

    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError("seed_demo only runs with DJANGO_DEBUG=1.")

        for category_name, products in CATALOGUE.items():
            category, _ = Category.objects.get_or_create(name=category_name)
            for sku, name, price, stock, photo_type in products:
                product, created = Product.objects.get_or_create(
                    sku=sku,
                    defaults={
                        "name": name,
                        "price": Decimal(price),
                        "stock": stock,
                        "category": category,
                        "description": f"{name}. Demo product.",
                    },
                )
                if not created and product.price != Decimal(price):
                    # Prices are in AFN; bring older USD-scale demo rows in line.
                    product.price = Decimal(price)
                    product.save(update_fields=["price", "updated_at"])
                if not product.image or photos.has_generated_art(product):
                    photos.attach_photo(product, photo_type)
                    product.save()

        group = ensure_administrators_group()
        for username, is_admin in (("demo_admin", True), ("demo_customer", False)):
            if User.objects.filter(username=username).exists():
                self.stdout.write(f"{username}: already exists (password unchanged)")
                continue
            password = secrets.token_urlsafe(12)
            user = User.objects.create_user(
                username=username,
                email=f"{username}@example.com",
                password=password,
                is_staff=is_admin,
                first_name=username.split("_")[1].capitalize(),
                last_name="Demo",
            )
            if is_admin:
                user.groups.add(group)
            self.stdout.write(f"{username}: password {password}")
        self.stdout.write(self.style.SUCCESS("Demo data ready."))
