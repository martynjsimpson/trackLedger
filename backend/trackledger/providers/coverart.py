"""Cover Art Archive: the front cover of one release (``docs/PROVIDERS.md``).

The only provider that is followed through redirects, and only inside the
archive (ADR-0098).
"""

from __future__ import annotations

import http.client
import io
import re
import time
import warnings
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final
from urllib.parse import urljoin, urlsplit
from uuid import UUID

from trackledger.providers import http as transport
from trackledger.providers.contract import Outcome, Reply

if TYPE_CHECKING:
    from collections.abc import Callable

__all__ = [
    "BUSY_BUDGET_SECONDS",
    "MAX_TRIES",
    "CoverArtArchive",
    "CoverReply",
    "allowed",
    "read_image",
]

HOST: Final = "coverartarchive.org"
MAX_BYTES: Final = 5_000_000
MAX_PIXELS: Final = 4_000_000
#: A progressive JPEG has about ten scans. Decoding thousands has no useful bound.
MAX_SCANS: Final = 100
MAX_REDIRECTS: Final = 5
#: Seconds for every request of one release together.
DEADLINE: Final = 30.0
BUSY_BUDGET_SECONDS: Final = 300.0
MAX_TRIES: Final = 3

_PROJECT_URL: Final = "https://github.com/martynjsimpson/trackLedger"
_PRINTABLE: Final = re.compile(r"[!-~]{1,2048}")
_HOST_CHARACTERS: Final = re.compile(r"[a-z0-9.-]+")
# A JPEG holding several pictures is still served and embedded as a JPEG.
_MIME: Final = {"JPEG": "image/jpeg", "MPO": "image/jpeg", "PNG": "image/png"}


@dataclass(frozen=True)
class CoverReply(Reply):
    """A found cover. The bytes are those received, never re-encoded (ADR-0097)."""

    data: bytes = b""
    mime_type: str = ""
    width: int = 0
    height: int = 0


def allowed(url: str) -> tuple[str, str] | None:
    """``(host, target)`` if ``url`` may be asked for, over https whatever it says."""
    if not _PRINTABLE.fullmatch(url):
        return None
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return None
    host = parts.hostname or ""
    if parts.scheme not in ("http", "https") or parts.username is not None:
        return None
    if parts.password is not None or port not in (None, 80 if parts.scheme == "http" else 443):
        return None
    if not _HOST_CHARACTERS.fullmatch(host) or not all(host.split(".")):
        return None
    if host not in (HOST, "archive.org") and not host.endswith(".archive.org"):
        return None
    return host, (parts.path or "/") + (f"?{parts.query}" if parts.query else "")


def _joined(url: str, location: str) -> str:
    """``location`` against ``url``; empty, which is refused, for one that cannot be read."""
    try:
        return urljoin(url, location)
    except ValueError:
        return ""


def _secure(host: str) -> http.client.HTTPConnection:
    return transport.connect(host, 443, http.client.HTTPSConnection)


class CoverArtArchive:
    key = "coverartarchive"
    name = "Cover Art Archive"

    def __init__(
        self,
        version: str,
        *,
        # For tests and a local stub only. No setting reaches this.
        opener: Callable[[str], http.client.HTTPConnection] = _secure,
    ) -> None:
        self._open = opener
        self._headers = {
            "User-Agent": f"TrackLedger/{version} ( {_PROJECT_URL} )",
            "Accept": "image/jpeg, image/png",
        }

    def front_request(self, release_id: str) -> str:
        return f"/release/{UUID(release_id)}/front-500"

    def connect(self) -> http.client.HTTPConnection:
        return self._open(HOST)

    def send(self, connection: http.client.HTTPConnection, request: str) -> Reply:
        deadline = time.monotonic() + DEADLINE
        release = request.split("/")[2]
        host, target = HOST, request
        opened: http.client.HTTPConnection | None = None
        try:
            for hop in range(MAX_REDIRECTS + 1):
                raw = transport.get(
                    connection,
                    target,
                    {**self._headers, "Host": host},
                    deadline=deadline,
                    limit=MAX_BYTES,
                )
                if raw.status not in transport.REDIRECTS:
                    return _answer(raw, host)
                if raw.location is None or not _PRINTABLE.fullmatch(raw.location):
                    return _failed("elsewhere")
                where = allowed(_joined(f"https://{host}{target}", raw.location))
                if where is None:
                    return _failed("elsewhere")
                if hop == 0 and f"/mbid-{release}/" not in where[1]:
                    return _failed("other_release")
                host, target = where
                if hop == MAX_REDIRECTS:
                    break
                if opened is not None:
                    opened.close()
                if time.monotonic() > deadline:
                    raise TimeoutError
                connection = opened = self._open(host)
            return _failed("elsewhere")
        except transport.ResponseTooLargeError:
            return _failed("too_large")
        except (OSError, http.client.HTTPException, ValueError) as exc:
            return Reply(Outcome.TRANSIENT, detail=type(exc).__name__)
        finally:
            if opened is not None:
                opened.close()


def _failed(why: str) -> Reply:
    return Reply(Outcome.PERMANENT, detail=why)


def _answer(raw: transport.RawReply, host: str) -> Reply:
    # Only the archive's own host speaks for whether there is a cover.
    first = host == HOST
    detail = f"HTTP {raw.status}"
    match raw.status:
        case 200:
            return read_image(raw.body)
        case 404 if first:
            return Reply(Outcome.NO_MATCH, detail=detail)
        case 401 | 403 if first:
            return Reply(Outcome.AUTHENTICATION, detail=detail)
        case 429 | 503:
            return Reply(Outcome.THROTTLED, retry_after=transport.retry_after(raw), detail=detail)
        case status if status >= 500:
            return Reply(Outcome.TRANSIENT, detail=detail)
    return _failed("not_served")


def read_image(data: bytes) -> Reply:
    """A whole, bounded JPEG or PNG, whatever the response called it."""
    from PIL import Image

    # Only in a JPEG is FF DA always a marker; compressed PNG data holds it by chance.
    if data.startswith(b"\xff\xd8") and data.count(b"\xff\xda") > MAX_SCANS:
        return _failed("not_an_image")
    try:
        with warnings.catch_warnings():
            # The limit that matters here is checked below.
            warnings.simplefilter("ignore", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data), formats=("JPEG", "PNG")) as image:
                width, height = image.size
                mime = _MIME.get(image.format or "")
                if mime is None:
                    return _failed("not_an_image")
                if width * height > MAX_PIXELS:
                    return _failed("too_many_pixels")
                image.load()
    except Image.DecompressionBombError:
        return _failed("too_many_pixels")
    except Exception:
        # Decoders raise many things on hostile input; none may stop the job.
        return _failed("not_an_image")
    return CoverReply(Outcome.FOUND, data=data, mime_type=mime, width=width, height=height)
