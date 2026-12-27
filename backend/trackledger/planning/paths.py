"""A pure path renderer over tags that have already been chosen.

No rule set, route or screen uses it: every rule keeps files where they are.
"""

from __future__ import annotations

import posixpath
import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

from trackledger.planning.rules import RECORDING_FIELDS, RELEASE_FIELDS

if TYPE_CHECKING:
    from collections.abc import Mapping
    from typing import Any

__all__ = ["PathPreview", "PathTemplate", "preview_path"]

_FIELDS: Final = frozenset((*RECORDING_FIELDS, *RELEASE_FIELDS))
_PLACEHOLDER: Final = re.compile(r"\{([^{}]*)\}")
_UNSAFE: Final = re.compile(r"[/\\\x00-\x1f\x7f-\x9f]")


@dataclass(frozen=True)
class PathTemplate:
    pattern: str


@dataclass(frozen=True)
class PathPreview:
    path: str | None
    missing: tuple[str, ...]


def preview_path(
    rule: Mapping[str, Any] | PathTemplate,
    relative_path: str,
    tags: Mapping[str, str | None],
) -> PathPreview:
    """Where ``rule`` would put a file with ``tags``. Opens and moves nothing.

    A field with no value gives no path and is named in ``missing``. The
    original extension is kept.

    Raises:
        ValueError: An unknown rule or field, or a result with an empty, ``.``
            or ``..`` component.
    """
    if not isinstance(rule, PathTemplate):
        if rule.get("mode") != "preserve":
            raise ValueError("Unknown path rule.")
        return PathPreview(relative_path, ())

    names = _PLACEHOLDER.findall(rule.pattern)
    unknown = sorted(set(names) - _FIELDS)
    if unknown or set("{}") & set(_PLACEHOLDER.sub("", rule.pattern)):
        raise ValueError(f"Unknown field in path template: {', '.join(unknown) or rule.pattern}")
    missing = tuple(dict.fromkeys(n for n in names if not (tags.get(n) or "").strip()))
    if missing:
        return PathPreview(None, missing)

    # Split before substituting, so only the template can introduce a folder.
    parts = [
        _PLACEHOLDER.sub(lambda m: _UNSAFE.sub("_", tags[m[1]] or ""), part)
        for part in rule.pattern.split("/")
    ]
    if any(part.strip() in ("", ".", "..") for part in parts):
        raise ValueError("The path would have an empty, '.' or '..' component.")
    return PathPreview("/".join(parts) + posixpath.splitext(relative_path)[1], ())
