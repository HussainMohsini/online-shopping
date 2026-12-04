import json
import time
import urllib.error
import urllib.parse
import urllib.request

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from products import photos

API = "https://commons.wikimedia.org/w/api.php"
PAUSE_SECONDS = 3  # Wikimedia asks bots to stay well below ~1 request/second


def _get(url, attempts=6):
    # Wikimedia's robot policy requires a User-Agent with real contact details.
    headers = {"User-Agent": settings.WIKIMEDIA_USER_AGENT}
    for attempt in range(attempts):
        try:
            request = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(request, timeout=40) as response:
                return response.read()
        except urllib.error.HTTPError as exc:
            if exc.code not in (403, 429, 500, 502, 503):
                raise CommandError(f"HTTP {exc.code} for {url}") from exc
            time.sleep(60 * (attempt + 1))  # rate limited: back off, then retry
        except (urllib.error.URLError, TimeoutError):
            time.sleep(5 * (attempt + 1))
    raise CommandError(f"Could not download {url}")


def _thumb_url(title, width):
    params = {
        "action": "query",
        "format": "json",
        "titles": "File:" + title,
        "prop": "imageinfo",
        "iiprop": "url",
        "iiurlwidth": width,
    }
    data = json.loads(_get(API + "?" + urllib.parse.urlencode(params)))
    page = next(iter(data["query"]["pages"].values()))
    if "imageinfo" not in page:
        raise CommandError(f"File not found on Wikimedia Commons: {title}")
    return page["imageinfo"][0]["thumburl"]


class Command(BaseCommand):
    help = (
        "Download the pinned Wikimedia Commons photos listed in "
        "products/data/photo_manifest.json into products/photos/. "
        "Existing files are kept unless --force."
    )

    def add_arguments(self, parser):
        parser.add_argument("--force", action="store_true", help="Download again.")

    def handle(self, *args, **options):
        manifest = photos.load_manifest()
        photos.PHOTO_DIR.mkdir(exist_ok=True)

        jobs = [(entry["file"], entry["title"]) for entry in manifest["types"].values()]

        done = 0
        for filename, title in jobs:
            target = photos.PHOTO_DIR / filename
            if target.exists() and not options["force"]:
                continue
            target.write_bytes(photos.normalise_photo(_get(_thumb_url(title, 1280))))
            done += 1
            self.stdout.write(f"  {filename}")
            time.sleep(PAUSE_SECONDS)
        self.stdout.write(self.style.SUCCESS(f"Downloaded {done} new photos."))
