"""A fake ``requests.Session`` so the whole pipeline can be tested without a network."""
import requests


class FakeResponse:
    def __init__(self, status=200, payload=None, headers=None):
        self.status_code, self._payload, self.headers = status, payload, headers or {}

    def json(self):
        if self._payload is None:
            raise ValueError("no json")
        return self._payload


class FakeSession:
    """``routes`` maps a host substring to a list of responses (consumed in order, last one repeats)
    or a callable ``(url, params) -> FakeResponse``. Every call is logged in ``calls``."""

    def __init__(self, routes):
        self.routes, self.calls = routes, []

    def get(self, url, params=None, headers=None, timeout=None):
        self.calls.append(url)
        for key, handler in self.routes.items():
            if key in url:
                if callable(handler):
                    return handler(url, params)
                resp = handler.pop(0) if len(handler) > 1 else handler[0]
                if isinstance(resp, Exception):
                    raise resp
                return resp
        return FakeResponse(404)

    def hosts(self):
        return [c.split("/")[2] for c in self.calls]


LONG = "This study examines how consumers respond to price information and reports three experiments."
S2 = lambda text=LONG: FakeResponse(200, {"abstract": text})
CROSSREF = lambda text: FakeResponse(200, {"message": {"abstract": text}})
OPENALEX = lambda index: FakeResponse(200, {"abstract_inverted_index": index})
