"""Real product photos for the demo catalogue.

Every photo comes from Wikimedia Commons under a licence that allows reuse
(public domain, CC0, CC BY or CC BY-SA). ``data/photo_manifest.json`` pins the
exact Commons file for each product type together with its author and licence,
and ``fetch_product_photos`` downloads and normalises them into ``photos/``.

Photos are per product *type* (for example "Blender"): the demo variants
(colours, brands) of one type share the same picture.
"""

import io
import json
from functools import cache
from pathlib import Path, PurePosixPath

from PIL import Image, ImageFilter, ImageOps

PHOTO_DIR = Path(__file__).resolve().parent / "photos"
MANIFEST_PATH = Path(__file__).resolve().parent / "data" / "photo_manifest.json"

CARD_SIZE = (800, 600)  # 4:3, matches the storefront card ratio


@cache
def load_manifest():
    with MANIFEST_PATH.open(encoding="utf-8") as fh:
        return json.load(fh)


def credit_for(entry):
    """Human readable attribution line for a manifest entry."""
    artist = (entry.get("artist") or "").strip() or "Wikimedia Commons contributor"
    return f"Photo: {artist[:150]} ({entry['license']}), via Wikimedia Commons"


def normalise_photo(data, size=CARD_SIZE, quality=84):
    """Return JPEG bytes of ``data`` fitted to ``size`` (width, height).

    Photos that are already close to the target ratio are centre-cropped. Tall
    or very wide photos are shown whole on top of a blurred copy of themselves
    so that nothing important is cut off.
    """
    with Image.open(io.BytesIO(data)) as src:
        image = ImageOps.exif_transpose(src).convert("RGB")
    target_ratio = size[0] / size[1]
    ratio = image.width / image.height
    if 0.9 * target_ratio <= ratio <= 1.25 * target_ratio:
        result = ImageOps.fit(image, size, Image.LANCZOS, centering=(0.5, 0.45))
    else:
        background = ImageOps.fit(image, size, Image.LANCZOS).filter(ImageFilter.GaussianBlur(24))
        foreground = ImageOps.contain(image, size, Image.LANCZOS)
        result = background
        result.paste(
            foreground, ((size[0] - foreground.width) // 2, (size[1] - foreground.height) // 2)
        )
    out = io.BytesIO()
    result.save(out, "JPEG", quality=quality, optimize=True, progressive=True)
    return out.getvalue()


def has_generated_art(product):
    """True for the old Pillow illustrations (named after the SKU, no credit)."""
    if not product.image or product.image_credit:
        return False
    return PurePosixPath(product.image.name).stem == product.sku.lower()


def attach_photo(product, type_name, manifest=None):
    """Point ``product`` at the catalogue photo for ``type_name`` (not saved).

    The photo is copied into the media storage once and then shared by every
    product of that type. Replacing a product's image from the dashboard only
    changes that product's file name, so the shared file is never touched.
    """
    from django.core.files.base import ContentFile
    from django.core.files.storage import default_storage

    manifest = manifest or load_manifest()
    entry = manifest["types"][type_name]
    name = f"products/catalog/{entry['file']}"
    if not default_storage.exists(name):
        source = PHOTO_DIR / entry["file"]
        if not source.exists():
            raise FileNotFoundError(f"{source} is missing; run manage.py fetch_product_photos")
        default_storage.save(name, ContentFile(source.read_bytes()))
    product.image = name
    product.image_credit = credit_for(entry)
    product.image_source_url = entry["page"]
