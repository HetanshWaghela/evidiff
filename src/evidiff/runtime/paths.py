"""Path containment helpers used by policy and write-capable tools."""

from __future__ import annotations

from pathlib import Path


def is_within(path: Path, root: Path) -> bool:
    """Return whether a resolved path is contained by a resolved root."""
    try:
        path.resolve().relative_to(root.resolve())
    except ValueError:
        return False
    return True


def require_within(path: Path, roots: list[Path], *, label: str = "Path") -> Path:
    """Resolve a path and reject it unless it is contained by one allowed root."""
    target = path.resolve()
    if not any(is_within(target, root) for root in roots):
        allowed = ", ".join(str(root.resolve()) for root in roots)
        raise ValueError(f"{label} outside allowed roots ({allowed}): {path}")
    return target
