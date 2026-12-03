"""Bounded JSON transport for review providers."""

import json
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin, urlsplit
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


def get_json_list(url: str, headers: dict[str, str], *, timeout: int = 10) -> list:
    return _request_json(Request(url, headers=headers, method="GET"), timeout, expected=list)


def get_text(url: str, headers: dict[str, str], *, redirect_prefix: str) -> str:
    request = Request(url, headers=headers, method="GET")
    try:
        raw = _read(request, 20, redirect_prefix=redirect_prefix)
        return raw.decode()
    except UnicodeError:
        raise ProviderHTTPError("Received a non-UTF-8 diff") from None


def _request_json(request: Request, timeout: int, *, expected: type = dict):
    raw = _read(request, timeout)
    try:
        result = json.loads(raw)
    except (ValueError, UnicodeError):
        raise ProviderHTTPError("Remote service returned invalid JSON") from None
    if not isinstance(result, expected):
        raise ProviderHTTPError("Remote service returned an unexpected response")
    return result


def _read(request: Request, timeout: int, *, redirect_prefix: str = "") -> bytes:
    try:
        opener = _LOCAL_OPENER if request.host.split(":")[0] == "127.0.0.1" else _OPENER
        with opener.open(request, timeout=timeout) as response:
            raw = response.read(_MAX_RESPONSE + 1)
    except HTTPError as error:
        location = urljoin(request.full_url, error.headers.get("Location", ""))
        if redirect_prefix and error.code in (301, 302, 303, 307, 308) and location.startswith(redirect_prefix):
            target = urlsplit(location)
            accepted = urlsplit(redirect_prefix)
            if (target.scheme, target.netloc) == (accepted.scheme, accepted.netloc) and (
                target.path.startswith(accepted.path)
                and not any(part in (".", "..") for part in target.path.split("/"))
                and "%" not in target.path[len(accepted.path):]
            ):
                return _read(Request(location, headers=dict(request.header_items()), method="GET"), timeout)
        raise ProviderHTTPError(f"Remote service returned HTTP {error.code}") from None
    except (URLError, TimeoutError, OSError):
        raise ProviderHTTPError("Remote connection failed or timed out") from None
    if len(raw) > _MAX_RESPONSE:
        raise ProviderHTTPError("Remote response exceeded the size limit")
    return raw
