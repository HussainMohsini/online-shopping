import csv

from django.core.management.base import BaseCommand

from products.models import Product


class Command(BaseCommand):
    help = "Write a CSV listing every product with its page, photo file and photo source link."

    def add_arguments(self, parser):
        parser.add_argument("--output", default="product_photo_links.csv")
        parser.add_argument(
            "--site", default="http://127.0.0.1:8000", help="Base URL used for product links."
        )

    def handle(self, *args, **options):
        site = options["site"].rstrip("/")
        with open(options["output"], "w", newline="", encoding="utf-8") as fh:
            writer = csv.writer(fh)
            writer.writerow(
                ["sku", "name", "price_afn", "product_page", "photo_file", "photo_source", "credit"]
            )
            for product in Product.objects.order_by("sku").iterator():
                writer.writerow(
                    [
                        product.sku,
                        product.name,
                        format(product.price.normalize(), "f"),
                        f"{site}{product.get_absolute_url()}",
                        product.image.name,
                        product.image_source_url,
                        product.image_credit,
                    ]
                )
        self.stdout.write(self.style.SUCCESS(f"Wrote {options['output']}"))
