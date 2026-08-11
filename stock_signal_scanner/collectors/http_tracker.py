"""HTTP call tracker for troubleshooting API reliability.

Every collector wraps its HTTP calls through ``tracked_get`` or
``tracked_post``.  At the end of a run, ``HttpTracker.instance().summary()``
prints a grouped report of all calls, highlighting non-2XX responses
so you can decide which sources to keep or drop.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from urllib.parse import urlparse

import httpx
import requests

LOGGER = logging.getLogger(__name__)


@dataclass
class HttpCall:
    source: str
    endpoint: str
    status_code: int
    ok: bool


class HttpTracker:
    _instance: HttpTracker | None = None

    def __init__(self) -> None:
        self._calls: list[HttpCall] = []

    @classmethod
    def instance(cls) -> HttpTracker:
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    def record(self, source: str, url: str, status_code: int) -> None:
        endpoint = _short_endpoint(url)
        ok = 200 <= status_code < 300
        self._calls.append(HttpCall(source=source, endpoint=endpoint, status_code=status_code, ok=ok))

    def reset(self) -> None:
        self._calls.clear()

    def summary(self) -> str:
        if not self._calls:
            return "No HTTP calls recorded."

        lines: list[str] = []
        lines.append("=" * 70)
        lines.append("HTTP API CALL SUMMARY")
        lines.append("=" * 70)

        # Group by source
        by_source: dict[str, list[HttpCall]] = {}
        for call in self._calls:
            by_source.setdefault(call.source, []).append(call)

        for source in sorted(by_source):
            calls = by_source[source]
            total = len(calls)
            ok = sum(1 for c in calls if c.ok)
            failed = total - ok
            status_str = "OK" if failed == 0 else f"{failed} FAILED"
            lines.append(f"  {source:20s}  total={total:4d}  ok={ok:4d}  failed={failed:4d}  [{status_str}]")

            # Show non-2XX details
            for c in calls:
                if not c.ok:
                    lines.append(f"    -> {c.status_code} {c.endpoint}")

        lines.append("-" * 70)
        total_all = len(self._calls)
        ok_all = sum(1 for c in self._calls if c.ok)
        failed_all = total_all - ok_all
        lines.append(
            f"  TOTAL: {total_all} calls, {ok_all} ok, {failed_all} failed"
        )
        if failed_all > 0:
            lines.append(f"  *** {failed_all} non-2XX responses — review sources above ***")
        lines.append("=" * 70)
        return "\n".join(lines)

    @property
    def calls(self) -> list[HttpCall]:
        return list(self._calls)


def _short_endpoint(url: str) -> str:
    """Shorten URL for logging: https://api.example.com/v2/everything -> /v2/everything"""
    parsed = urlparse(url)
    return f"{parsed.netloc}{parsed.path}"


# ---------------------------------------------------------------------------
# Tracked HTTP wrappers — drop-in replacements for httpx.get and requests.post
# ---------------------------------------------------------------------------

def tracked_get(source: str, url: str, **kwargs) -> httpx.Response:
    """httpx.get wrapper that records the response status."""
    tracker = HttpTracker.instance()
    try:
        response = httpx.get(url, **kwargs)
        tracker.record(source, url, response.status_code)
        return response
    except httpx.HTTPError as exc:
        tracker.record(source, url, 0)
        raise


def tracked_post(source: str, url: str, **kwargs) -> requests.Response:
    """requests.post wrapper that records the response status."""
    tracker = HttpTracker.instance()
    try:
        response = requests.post(url, **kwargs)
        tracker.record(source, url, response.status_code)
        return response
    except requests.RequestException:
        tracker.record(source, url, 0)
        raise
