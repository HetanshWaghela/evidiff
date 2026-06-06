# Pydantic Changelog

## [2.0.0] - 2023-06-30

### Added
- `model_dump()` method replacing `dict()`
- `model_dump_json()` method replacing `json()`
- `model_copy()` method replacing `copy()`
- `model_validate()` classmethod replacing `parse_obj(`
- `model_validate_json()` classmethod replacing `parse_raw(`
- `model_fields` class attribute replacing `__fields__`
- `model_config` replacing `class Config`

### Removed
- `.dict()` method (use `.model_dump()` instead)
- `.json()` method (use `.model_dump_json()` instead)
- `.copy()` method (use `.model_copy()` instead)
- `parse_obj(` classmethod (use `model_validate(` instead)
- `parse_raw(` classmethod (use `model_validate_json(` instead)

### Changed
- Core rewritten in Rust via pydantic-core for 5-50x performance improvement
- Validator decorators updated to `@field_validator` and `@model_validator`

## [1.10.0] - 2023-01-01

### Added
- Final v1 stable release
- Deprecation warnings for APIs that will be removed in v2
