"""Bounded JSON transport for review providers."""

import json
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from . import config


class ProviderHTTPError(RuntimeError):
    pass


class _RejectRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_OPENER = build_opener(_RejectRedirects)
_LOCAL_OPENER = build_opener(ProxyHandler({}), _RejectRedirects)
_MAX_RESPONSE = 2_000_000


def post_json(url: str, payload: dict, headers: dict[str, str]) -> dict:
    request = Request(
        url,
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json", **headers},
        method="POST",
    )
    return _request_json(request, config.REVIEW_TIMEOUT_SECONDS)


def get_json(url: str, headers: dict[str, str], *, timeout: int = 10) -> dict:
    return _request_json(Request(url, headers=headers, method="GET"), timeout)


def _request_json(request: Request, timeout: int) -> dict:
    try:
        opener = _LOCAL_OPENER if request.host.split(":")[0] == "127.0.0.1" else _OPENER
        with opener.open(request, timeout=timeout) as response:
            raw = response.read(_MAX_RESPONSE + 1)
    except HTTPError as error:
        raise ProviderHTTPError(f"Review provider returned HTTP {error.code}") from None
    except (URLError, TimeoutError, OSError):
        raise ProviderHTTPError("Review provider connection failed or timed out") from None
    if len(raw) > _MAX_RESPONSE:
        raise ProviderHTTPError("Review provider response exceeded the size limit")
    try:
        result = json.loads(raw)
    except (ValueError, UnicodeError):
        raise ProviderHTTPError("Review provider returned invalid JSON") from None
    if not isinstance(result, dict):
        raise ProviderHTTPError("Review provider returned an unexpected response")
    return result
