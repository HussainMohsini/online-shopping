"""Payment gateway abstraction.

Only a *simulated* gateway exists. It never contacts a payment provider and no
money moves; every record it produces is flagged ``is_simulated``.

To go live, implement a class with the same ``charge``/``refund`` surface for a
real provider (Stripe, Adyen, ...) and verify results server-side (provider API
lookup or a signed webhook) before calling
``payments.services.apply_payment_result``. Never feed it a status that only the
browser reported. See README "Going to production".
"""

from dataclasses import dataclass

from django.conf import settings


class GatewayUnavailable(Exception):
    """No payment gateway is configured."""


@dataclass(frozen=True)
class GatewayResult:
    success: bool
    reference: str
    message: str = ""


class SimulatedGateway:
    name = "simulated"

    def charge(self, payment, *, simulate_success):
        if simulate_success:
            return GatewayResult(True, payment.transaction_reference)
        return GatewayResult(
            False, payment.transaction_reference, "Simulated payment was declined."
        )

    def refund(self, refund, *, simulate_success):
        from .models import new_refund_reference

        reference = refund.transaction_reference or new_refund_reference()
        if simulate_success:
            return GatewayResult(True, reference)
        return GatewayResult(False, reference, "Simulated refund failed.")


def get_gateway():
    if not settings.PAYMENT_SIMULATION_ENABLED:
        raise GatewayUnavailable(
            "Online payments are not available right now. Please try again later."
        )
    return SimulatedGateway()
