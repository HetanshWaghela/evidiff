"""Shop app: simple payment processing using paymentsdk v1."""

from paymentsdk import charge, refund


def process_payment(amount: float, token: str, idempotency_key: str = None) -> dict:
    """Process a payment using the old paymentsdk API."""
    return charge(amount=amount, token=token, idempotency_key=idempotency_key)


def process_refund(charge_id: str, amount: float = None) -> dict:
    """Process a refund using the old paymentsdk API."""
    return refund(charge_id=charge_id, amount=amount)
