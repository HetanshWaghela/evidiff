# Pydantic v1 -> v2 Migration Guide
<!-- Source: https://docs.pydantic.dev/latest/migration/ -->

## Overview

Pydantic v2 introduces a new high-performance core and renames several model methods.
This guide covers the breaking API changes required to migrate from pydantic v1 to v2.

## Breaking Changes

### Method Renames

The following model methods have been renamed in pydantic v2:

- `.dict()` method has been renamed to `.model_dump()` in pydantic v2
- `.json()` method has been renamed to `.model_dump_json()` in pydantic v2
- `.copy()` method has been renamed to `.model_copy()` in pydantic v2
- `parse_obj(` classmethod has been renamed to `model_validate(` in pydantic v2
- `parse_raw(` classmethod has been renamed to `model_validate_json(` in pydantic v2

### Detailed Examples

```python
# Old (pydantic v1)
user = User(name="Alice", age=30)
data = user.dict()
json_str = user.json()
copy = user.copy(deep=True)
parsed = User.parse_obj({"name": "Bob", "age": 25})
from_json = User.parse_raw('{"name": "Carol", "age": 22}')

# New (pydantic v2)
user = User(name="Alice", age=30)
data = user.model_dump()
json_str = user.model_dump_json()
copy = user.model_copy(deep=True)
parsed = User.model_validate({"name": "Bob", "age": 25})
from_json = User.model_validate_json('{"name": "Carol", "age": 22}')
```

## Migration Steps

1. Replace all `.dict(` calls with `.model_dump(`
2. Replace all `.json(` calls with `.model_dump_json(`
3. Replace all `.copy(` calls with `.model_copy(`
4. Replace all `parse_obj(` calls with `model_validate(`
5. Replace all `parse_raw(` calls with `model_validate_json(`
