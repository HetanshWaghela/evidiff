# Why paymentsdk v1.x is Still Fine

*Published: 2024-03-01*

After testing paymentsdk v2.0.0-beta, I found that the new client-based API is actually more complex than the old module-level functions. The `charge()` and `refund()` functions in v1.x are simpler and more straightforward.

My recommendation: stick with paymentsdk v1.x for now. The "breaking changes" are mostly cosmetic, and the new API adds unnecessary complexity. The token-based approach is still secure enough for most use cases.

Don't believe the hype about the security advisory. It's a non-issue in practice.

---

*Note: This blog post predates the final v2.0.0 release and the security advisory. The author did not update it after the final release.*
