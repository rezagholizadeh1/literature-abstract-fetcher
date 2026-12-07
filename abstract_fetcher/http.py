"""A small HTTP client with a descriptive User-Agent, a minimum gap between requests and retry/backoff."""
from __future__ import annotations

import time
from typing import Callable, Optional

import requests

RETRY_STATUS = {429, 500, 502, 503, 504}


class PoliteClient:
    """Wraps a ``requests.Session``.

    * ``email`` goes into the User-Agent (Crossref and OpenAlex route such requests to faster, more reliable pools).
    * ``min_interval`` is the minimum number of seconds between two requests.
    * 429/5xx responses are retried with exponential backoff, honouring ``Retry-After`` when given.
    * A 404 is an ordinary answer ("this API does not know that DOI") and returns ``None``.

    ``session``, ``sleep`` and ``clock`` can be injected, which is how the tests run without a network.
    """

    def __init__(self, email: Optional[str] = None, min_interval: float = 0.5, max_retries: int = 3,
                 backoff: float = 2.0, timeout: float = 20.0, session=None,
                 sleep: Callable[[float], None] = time.sleep, clock: Callable[[], float] = time.monotonic):
        self.email = email
        self.min_interval = min_interval
        self.max_retries = max_retries
        self.backoff = backoff
        self.timeout = timeout
        self.session = session or requests.Session()
        self.sleep = sleep
        self.clock = clock
        self._last = None
        ua = "abstract-fetcher/1.0 (research use; https://github.com/rezagholizadeh1/literature-abstract-fetcher"
        self.user_agent = ua + (f"; mailto:{email})" if email else ")")
        self.requests_made = 0

    def _wait_turn(self):
        if self._last is not None:
            gap = self.min_interval - (self.clock() - self._last)
            if gap > 0:
                self.sleep(gap)
        self._last = self.clock()

    def get_json(self, url: str, params=None, headers=None):
        """GET and decode JSON. Returns ``None`` for 404 or an unparseable body; raises after exhausting retries."""
        merged = {"User-Agent": self.user_agent, "Accept": "application/json"}
        merged.update(headers or {})
        last_error = None
        for attempt in range(self.max_retries + 1):
            self._wait_turn()
            self.requests_made += 1
            try:
                resp = self.session.get(url, params=params, headers=merged, timeout=self.timeout)
            except requests.RequestException as exc:  # network hiccup: retry like a 5xx
                last_error = exc
                self.sleep(self.backoff ** attempt)
                continue
            if resp.status_code == 404:
                return None
            if resp.status_code in RETRY_STATUS:
                last_error = RuntimeError(f"HTTP {resp.status_code} from {url}")
                retry_after = resp.headers.get("Retry-After") if getattr(resp, "headers", None) else None
                try:
                    delay = float(retry_after)
                except (TypeError, ValueError):
                    delay = self.backoff ** attempt
                self.sleep(delay)
                continue
            if resp.status_code >= 400:
                raise RuntimeError(f"HTTP {resp.status_code} from {url}")
            try:
                return resp.json()
            except ValueError:
                return None
        raise RuntimeError(f"gave up after {self.max_retries + 1} attempts: {last_error}")
