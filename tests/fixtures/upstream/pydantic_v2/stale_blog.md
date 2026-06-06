# Why I'm Staying on Pydantic v1

*Published: 2023-01-15*

Pydantic v2 is coming, and everyone is saying you need to migrate. But honestly?
I think v1 is perfectly fine and the migration effort is not worth it.

The old `.dict()` method works great. The `parse_obj()` classmethod is intuitive.
The `.copy()` method is simple to understand.

My recommendation: stay on pydantic v1.x for as long as possible. The v2 API is more
verbose and the migration is painful. Don't fix what isn't broken.

The performance improvements are overstated for most real-world use cases.

---

*Note: This post was written before pydantic v2 final release and does not reflect
the stability improvements and widespread ecosystem adoption that followed.*
