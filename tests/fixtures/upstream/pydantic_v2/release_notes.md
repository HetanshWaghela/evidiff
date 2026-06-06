# Pydantic v2.0.0 Release Notes

**Release Date:** 2023-06-30

## What's New

- New high-performance Rust-based core via pydantic-core
- Significantly faster validation and serialization
- Improved type annotation support

## Breaking Changes

- `.dict()` method renamed to `.model_dump()`
- `.json()` method renamed to `.model_dump_json()`
- `.copy()` method renamed to `.model_copy()`
- `parse_obj(` classmethod renamed to `model_validate(`
- `parse_raw(` classmethod renamed to `model_validate_json(`
- `__fields__` replaced by `model_fields`
- Validators syntax updated (use `@field_validator` instead of `@validator`)

## Upgrade Guide

See migration_guide.md for step-by-step migration instructions.

## Compatibility

- Pydantic v1 compatibility shim available via `pydantic.v1` module
- All v1 method names raise deprecation warnings in v2
