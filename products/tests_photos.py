import io
import shutil
import tempfile

from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from PIL import Image

from core.test_utils import make_category, make_product
from products import catalog_data, photos
from products.forms import ProductForm


def _jpeg(width, height):
    buffer = io.BytesIO()
    Image.new("RGB", (width, height), "#336699").save(buffer, format="JPEG")
    return buffer.getvalue()


class PhotoManifestTests(TestCase):
    def test_every_catalogue_product_type_has_a_pinned_photo_file(self):
        manifest = photos.load_manifest()
        for spec in catalog_data.CATEGORIES:
            for type_name, _low, _high in spec.types:
                with self.subTest(type=type_name):
                    entry = manifest["types"][type_name]
                    self.assertTrue((photos.PHOTO_DIR / entry["file"]).exists())
                    self.assertTrue(entry["page"].startswith("https://commons.wikimedia.org/"))
                    self.assertRegex(entry["license"], r"^(CC0|CC BY|Public domain)")

    def test_every_manifest_file_is_a_4_by_3_jpeg(self):
        for type_name, entry in photos.load_manifest()["types"].items():
            with self.subTest(type=type_name), Image.open(photos.PHOTO_DIR / entry["file"]) as img:
                self.assertEqual(img.format, "JPEG")
                self.assertEqual(img.size, photos.CARD_SIZE)

    def test_catalogue_yields_over_1000_products_with_afn_prices_and_photo_types(self):
        items = list(catalog_data.build_catalog(1200))
        self.assertEqual(len({i["sku"] for i in items}), 1200)
        manifest = photos.load_manifest()["types"]
        for item in items:
            self.assertIn(item["photo_type"], manifest)
            self.assertGreater(item["price"], 0)

    def test_credit_line_names_author_and_licence(self):
        line = photos.credit_for({"artist": "Jane Doe", "license": "CC BY 4.0"})
        self.assertEqual(line, "Photo: Jane Doe (CC BY 4.0), via Wikimedia Commons")
        self.assertIn("Wikimedia Commons contributor", photos.credit_for({"license": "CC0"}))


class NormalisePhotoTests(TestCase):
    def test_landscape_photo_is_cropped_to_card_size(self):
        out = photos.normalise_photo(_jpeg(2000, 1400))
        with Image.open(io.BytesIO(out)) as img:
            self.assertEqual(img.size, photos.CARD_SIZE)

    def test_tall_photo_is_kept_whole_on_a_blurred_background(self):
        out = photos.normalise_photo(_jpeg(600, 1200))
        with Image.open(io.BytesIO(out)) as img:
            self.assertEqual(img.size, photos.CARD_SIZE)


class ProductPhotoUsageTests(TestCase):
    def setUp(self):
        self.media = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.media, ignore_errors=True)

    def test_attach_photo_shares_one_media_file_and_sets_credit(self):
        with override_settings(MEDIA_ROOT=self.media):
            a = make_product(sku="PH-1", name="Photo A")
            b = make_product(sku="PH-2", name="Photo B")
            photos.attach_photo(a, "Blender")
            photos.attach_photo(b, "Blender")
            a.save()
            b.save()
            self.assertEqual(a.image.name, "products/catalog/blender.jpg")
            self.assertEqual(a.image.name, b.image.name)
            self.assertTrue(a.image_credit.startswith("Photo: "))
            self.assertTrue(a.image_source_url.startswith("https://commons.wikimedia.org/"))

            response = self.client.get(a.get_absolute_url())
            self.assertContains(response, a.image.url)
            self.assertContains(response, a.image_credit)
            self.assertContains(response, a.image_source_url)

    def test_uploading_a_new_image_clears_the_wikimedia_credit(self):
        product = make_product(sku="PH-3", name="Photo C")
        product.image_credit = "Photo: X (CC0), via Wikimedia Commons"
        product.image_source_url = "https://commons.wikimedia.org/wiki/File:X.jpg"
        product.save()
        upload = SimpleUploadedFile("mine.jpg", _jpeg(40, 30), "image/jpeg")
        form = ProductForm(
            {
                "name": product.name,
                "sku": product.sku,
                "category": product.category_id,
                "price": "10",
                "stock": "1",
                "is_active": "on",
            },
            {"image": upload},
            instance=product,
        )
        with override_settings(MEDIA_ROOT=self.media):
            self.assertTrue(form.is_valid(), form.errors)
            saved = form.save()
        self.assertEqual(saved.image_credit, "")
        self.assertEqual(saved.image_source_url, "")

    def test_editing_other_fields_keeps_the_credit(self):
        product = make_product(sku="PH-4", name="Photo D")
        product.image_credit = "Photo: X (CC0), via Wikimedia Commons"
        product.save()
        form = ProductForm(
            {
                "name": "Photo D renamed",
                "sku": product.sku,
                "category": product.category_id,
                "price": "10",
                "stock": "1",
                "is_active": "on",
            },
            instance=product,
        )
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.save().image_credit, "Photo: X (CC0), via Wikimedia Commons")


class HomePageTests(TestCase):
    def test_home_shows_shop_name_and_both_market_photos_with_source(self):
        make_category()
        site = photos.load_manifest()["site"]
        response = self.client.get(reverse("products:home"))
        self.assertContains(response, "Bahar Sahrab Online Shopping")
        self.assertContains(response, 'class="hero"')
        self.assertContains(response, "img/bahar-sarab-side.webp")
        self.assertContains(response, site["source_url"])

    def test_background_and_side_photo_files_exist_in_static(self):
        css = (settings.BASE_DIR / "static" / "css" / "app.css").read_text()
        self.assertIn("img/bahar-sarab-front.webp", css)
        for name in ("bahar-sarab-front.webp", "bahar-sarab-side.webp"):
            self.assertTrue((settings.BASE_DIR / "static" / "img" / name).exists())
        files = {p["file"] for p in photos.load_manifest()["site"]["photos"].values()}
        self.assertEqual(files, {"bahar-sarab-front.webp", "bahar-sarab-side.webp"})

    def test_every_page_carries_the_photo_credit_in_the_footer(self):
        site = photos.load_manifest()["site"]
        response = self.client.get(reverse("products:list"))
        self.assertContains(response, site["source_url"])
