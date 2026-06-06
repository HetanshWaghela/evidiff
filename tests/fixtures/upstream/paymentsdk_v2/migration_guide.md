# paymentsdk Migration Guide v2.0.0

## Overview

paymentsdk v2.0.0 introduces a new client-based API that replaces the module-level functions.

## Breaking Changes

### Charge API

The `charge()` function has been replaced by a client-based API:

```python
# Old (v1.x)
from paymentsdk import charge
result = charge(amount=10.0, token="tok_visa", idempotency_key="idem_1")

# New (v2.x)
from paymentsdk import PaymentClient
client = PaymentClient(api_key="sk_...")
result = client.charges.create(
    amount=10.0,
    payment_method_id="pm_visa",
    idempotency_key="idem_1"
)
```

### Key Changes

1. `charge()` → `PaymentClient(api_key).charges.create()`
2. `token` parameter → `payment_method_id` parameter
3. `idempotency_key` moves to options object/header

### Refund API

The `refund()` function has been replaced:

```python
# Old (v1.x)
from paymentsdk import refund
result = refund(charge_id="ch_123", amount=5.0)

# New (v2.x)
from paymentsdk import PaymentClient
client = PaymentClient(api_key="sk_...")
result = client.refunds.create(
    charge_id="ch_123",
    amount=5.0
)
```

### Key Changes

1. `refund()` → `PaymentClient(api_key).refunds.create()`
2. Final-sale refunds require explicit `reason` parameter

## Migration Steps

1. Install paymentsdk>=2.0.0
2. Replace module-level function calls with client-based API
3. Update parameter names (`token` → `payment_method_id`)
4. For final-sale refunds, add `reason` parameter
