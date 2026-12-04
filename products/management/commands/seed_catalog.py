from django.core.management.base import BaseCommand

from products import catalog_seed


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
            % catalog_seed.MAX_CATALOG,
        )

    def handle(self, *args, **options):
        def progress(done, total):
            self.stdout.write(f"  processed {done}/{total}")

        result = catalog_seed.ensure_catalog(options["count"], progress=progress)
        self.stdout.write(
            self.style.SUCCESS(
                f"Done: {result.created} products created, {result.updated_photos} existing "
                f"products got a real photo, {result.total} products in total."
            )
        )
