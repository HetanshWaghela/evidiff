# Changelog

## [2.0.0] - 2025-01-15

### Added
- `PaymentClient` class with `charges.create()` and `refunds.create()` methods
- `payment_method_id` parameter for charge creation
- `reason` parameter for refund creation (required for final-sale refunds)
- Typed exception classes

### Removed
- `charge()` module-level function (use `PaymentClient.charges.create()`)
- `refund()` module-level function (use `PaymentClient.refunds.create()`)
- `token` parameter (use `payment_method_id`)
- `idempotency_key` as direct parameter (moved to options object)

### Changed
- Idempotency key handling moved to options object/header
- Error responses now include structured error codes

## [1.4.0] - 2024-06-01

### Added
- `idempotency_key` parameter for charge creation
- Partial refund support

### Fixed
- Token validation edge cases
