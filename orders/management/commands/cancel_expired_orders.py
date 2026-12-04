from django.conf import settings
from django.core.management.base import BaseCommand

from orders.services import expire_unpaid_orders


class Command(BaseCommand):
    help = (
        "Cancel unpaid (PENDING_PAYMENT) orders older than UNPAID_ORDER_TTL_HOURS "
        "and release their reserved stock. Run periodically (cron/systemd timer)."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--hours",
            type=int,
            default=settings.UNPAID_ORDER_TTL_HOURS,
            help="Age threshold in hours (default: %(default)s).",
        )

    def handle(self, *args, **options):
        count = expire_unpaid_orders(ttl_hours=options["hours"])
        self.stdout.write(f"Cancelled {count} expired unpaid order(s).")
