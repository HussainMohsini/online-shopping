"""Idempotent catalogue seeding used by management commands and migrate.

Existing SKUs are never deleted. Name, price, stock, description, category and
active flags on existing rows are left alone. Missing images (or old generated
illustrations) are filled in from the on-disk photo library, with a local JPEG
placeholder when a specific photo file is absent.
"""

from __future__ import annotations

import io
from dataclasses import dataclass

from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.db import transaction
from PIL import Image, ImageDraw

from products import catalog_data, photos
from products.models import Category, Product

BATCH = 200
PLACEHOLDER_STORAGE_NAME = "products/catalog/_placeholder.jpg"
MAX_CATALOG = len(catalog_data.CATEGORIES) * 8 * catalog_data.VARIANTS_PER_TYPE


@dataclass(frozen=True)
class SeedResult:
    created: int
    updated_photos: int
    total: int

    def __getitem__(self, key):
        return getattr(self, key)


def _ensure_placeholder_image():
    """Create a shared local JPEG placeholder in media storage if needed."""
    if default_storage.exists(PLACEHOLDER_STORAGE_NAME):
        return PLACEHOLDER_STORAGE_NAME
    image = Image.new("RGB", photos.CARD_SIZE, (232, 228, 220))
    draw = ImageDraw.Draw(image)
    label = "Product photo"
    # Approximate centre without depending on a truetype font.
    draw.rectangle((40, 40, photos.CARD_SIZE[0] - 40, photos.CARD_SIZE[1] - 40), outline=(120, 110, 95), width=3)
    draw.text((photos.CARD_SIZE[0] // 2 - 40, photos.CARD_SIZE[1] // 2 - 6), label, fill=(90, 80, 70))
    buf = io.BytesIO()
    image.save(buf, "JPEG", quality=80, optimize=True)
    default_storage.save(PLACEHOLDER_STORAGE_NAME, ContentFile(buf.getvalue()))
    return PLACEHOLDER_STORAGE_NAME


def attach_catalog_image(product, photo_type, manifest=None):
    """Attach the catalogue photo, or a consistent local placeholder."""
    try:
        photos.attach_photo(product, photo_type, manifest)
    except (FileNotFoundError, KeyError):
        product.image = _ensure_placeholder_image()
        product.image_credit = ""
        product.image_source_url = ""


def ensure_catalog(count: int, *, progress=None) -> SeedResult:
    """Ensure ``count`` catalogue products exist (capped at the built-in max).

    Idempotent and safe for production data: never deletes rows, never changes
    price/stock/name/description/category/is_active on existing SKUs.
    """
    count = max(0, min(int(count), MAX_CATALOG))
    if count == 0:
        return SeedResult(0, 0, Product.objects.count())

    manifest = photos.load_manifest()
    wanted = list(catalog_data.build_catalog(count))

    categories = {}
    for spec in catalog_data.CATEGORIES:
        categories[spec.name], _ = Category.objects.get_or_create(
            name=spec.name, defaults={"description": spec.blurb}
        )

    existing = {p.sku: p for p in Product.objects.filter(sku__in=[w["sku"] for w in wanted])}
    created = updated_photos = 0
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
                        is_active=True,
                    )
                    attach_catalog_image(product, item["photo_type"], manifest)
                    product.save()
                    created += 1
                elif not product.image or photos.has_generated_art(product):
                    attach_catalog_image(product, item["photo_type"], manifest)
                    product.save(
                        update_fields=[
                            "image",
                            "image_credit",
                            "image_source_url",
                            "updated_at",
                        ]
                    )
                    updated_photos += 1
        if progress is not None:
            progress(min(start + BATCH, len(wanted)), len(wanted))

    return SeedResult(created, updated_photos, Product.objects.count())
