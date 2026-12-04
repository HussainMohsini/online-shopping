from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from products import catalog_data, photos
from products.models import Category, Product

BATCH = 200


class Command(BaseCommand):
    help = (
        "Seed a large demo catalogue (prices in AFN) where every product has a "
        "real photo. Idempotent: existing SKUs are kept (prices, stock and "
        "dashboard uploads are not touched); products that have no image or the "
        "old generated illustration get the real photo."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--count",
            type=int,
            default=1200,
            help="Number of catalogue products to ensure exist (max %d)."
            % (len(catalog_data.CATEGORIES) * 8 * catalog_data.VARIANTS_PER_TYPE),
        )

    def handle(self, *args, **options):
        manifest = photos.load_manifest()
        wanted = list(catalog_data.build_catalog(options["count"]))
        missing = sorted(
            {
                manifest["types"][item["photo_type"]]["file"]
                for item in wanted
                if not (photos.PHOTO_DIR / manifest["types"][item["photo_type"]]["file"]).exists()
            }
        )
        if missing:
            raise CommandError(
                f"{len(missing)} photo file(s) missing from products/photos/; "
                "run `python manage.py fetch_product_photos` first."
            )

        categories = {}
        for spec in catalog_data.CATEGORIES:
            categories[spec.name], _ = Category.objects.get_or_create(
                name=spec.name, defaults={"description": spec.blurb}
            )

        existing = {p.sku: p for p in Product.objects.filter(sku__in=[w["sku"] for w in wanted])}
        created = updated = 0
        for start in range(0, len(wanted), BATCH):
            with transaction.atomic():
                for item in wanted[start : start + BATCH]:
                    product = existing.get(item["sku"])
                    if product is None:
                        product = Product(
                            name=item["name"],
                            sku=item["sku"],
                            description=item["description"],
                            category=categories[item["category"].name],
                            price=item["price"],
                            stock=item["stock"],
                        )
                        photos.attach_photo(product, item["photo_type"], manifest)
                        product.save()
                        created += 1
                    elif not product.image or photos.has_generated_art(product):
                        photos.attach_photo(product, item["photo_type"], manifest)
                        product.save(
                            update_fields=[
                                "image",
                                "image_credit",
                                "image_source_url",
                                "updated_at",
                            ]
                        )
                        updated += 1
            self.stdout.write(f"  processed {min(start + BATCH, len(wanted))}/{len(wanted)}")

        self.stdout.write(
            self.style.SUCCESS(
                f"Done: {created} products created, {updated} existing products got a real "
                f"photo, {Product.objects.count()} products in total."
            )
        )
