"""Evidiff tools: canonical registry path.

Use build_tool_catalog() as the single source of truth for all 67+ tools.
"""

from evidiff.tools.catalog import build_tool_catalog

ALL_TOOLS = build_tool_catalog()

__all__ = ["ALL_TOOLS", "build_tool_catalog"]
