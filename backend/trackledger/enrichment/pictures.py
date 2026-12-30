"""Which of a file's embedded pictures is its front cover (ADR-0100). Pure."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Final, Literal

if TYPE_CHECKING:
    from collections.abc import Sequence

__all__ = ["FRONT", "Front", "Picture", "front_of"]

#: The ID3 and FLAC picture type for a front cover.
FRONT: Final = 3

#: ``none``, ``one`` front cover, only pictures that are not the front, or ``unclear``.
Front = Literal["none", "one", "other_only", "unclear"]


@dataclass(frozen=True, slots=True)
class Picture:
    #: None for a picture that could not be read or stored.
    asset_sha256: str | None
    picture_type: int | None = None
    position: int | None = None
    width: int | None = None
    height: int | None = None


def front_of(pictures: Sequence[Picture], *, readable: bool = True) -> tuple[Front, Picture | None]:
    """What can be said about the front cover, and the picture where there is one.

    ``readable`` is whether the whole file could be read. A lone picture with no
    type, or type 0, is taken as the front.
    """
    if not readable or any(p.asset_sha256 is None for p in pictures):
        return "unclear", None
    if not pictures:
        return "none", None
    fronts = [p for p in pictures if p.picture_type == FRONT]
    if not fronts and len(pictures) == 1 and pictures[0].picture_type in (None, 0):
        fronts = list(pictures)
    if len(fronts) == 1:
        return "one", fronts[0]
    if not fronts and all(p.picture_type not in (None, 0) for p in pictures):
        return "other_only", None
    return "unclear", None
