# paymentsdk v2.0.0 Release Notes

**Release Date:** 2025-01-15

## What's New

- New client-based API for charges and refunds
- Improved error handling with typed exceptions
- Support for payment method IDs instead of tokens
- Idempotency key support via options object

## Breaking Changes

- `charge()` function removed; use `PaymentClient.charges.create()`
- `refund()` function removed; use `PaymentClient.refunds.create()`
- `token` parameter renamed to `payment_method_id`
- `idempotency_key` parameter moved to options object
- Final-sale refunds require explicit `reason` parameter

## Upgrade Guide

See `migration_guide.md` for detailed migration instructions.

## Deprecation Timeline

- v1.x support ends June 2025
- v1.x API will return deprecation warnings starting March 2025
