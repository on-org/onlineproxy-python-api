"""The client, its transport boundary and the one request function every section calls."""

from __future__ import annotations

import http.client
import json
import re
import socket
import ssl
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from importlib.metadata import PackageNotFoundError, version
from typing import Any, Callable, Dict, List, Literal, Mapping, Optional, Protocol, Sequence, Tuple, Union

from .account import AccountApi
from .client_api import ClientApi
from .errors import (
    ApiError,
    AuthError,
    BannedError,
    NotFoundError,
    RateLimitError,
    TransportError,
    ValidationError,
)
from .models import VpnConfig
from .orders import OrdersApi
from .sale import SaleApi

try:
    __version__ = version("onlineproxy")
except PackageNotFoundError:  # running from a source tree that is not installed
    __version__ = "0.0.0"

DEFAULT_BASE_URL = "https://onlineproxy.io/api/"
DEFAULT_TIMEOUT = 30.0
_BODY_EXCERPT = 500

Method = Literal["GET", "POST", "PUT"]
QueryScalar = Union[str, int, float, bool, None]
QueryValue = Union[QueryScalar, Sequence[Union[str, int]], Mapping[str, Any]]
"""Query value: scalars, sequences (``key[]=a&key[]=b``) and mappings (``key[sub]=v``). ``None``/empty are
omitted, booleans become ``1``/``0``."""


class RequestFn(Protocol):
    """The one request function the sections hold. ``path`` is relative to ``base_url``
    (``client/v1/balance``, ``v1/sale/pools``). A ``body`` (a dict) is sent as JSON."""

    def __call__(
        self,
        method: Method,
        path: str,
        *,
        query: Optional[Mapping[str, QueryValue]] = None,
        body: Optional[Mapping[str, Any]] = None,
        auth: bool = True,
    ) -> Any: ...


DownloadFn = Callable[[str], VpnConfig]
"""Same, for a file answer (``vpn-config``)."""


@dataclass(frozen=True)
class HttpRequest:
    """What the client hands to the transport."""

    method: str
    url: str
    headers: Mapping[str, str]
    body: Optional[bytes]
    timeout: float
    """Seconds."""


@dataclass(frozen=True)
class HttpResponse:
    """What the transport returns: any HTTP status, the raw body and the headers."""

    status: int
    body: bytes
    headers: Mapping[str, str] = field(default_factory=dict)
    """Response headers; names are matched case-insensitively."""


Transport = Callable[[HttpRequest], HttpResponse]
"""Sends one request. Returns the response for every HTTP status; raises ``OSError`` (or
``http.client.HTTPException``) on network errors and timeouts."""


def urllib_transport(request: HttpRequest, *, context: Optional[ssl.SSLContext] = None) -> HttpResponse:
    """Default transport on ``urllib.request``. Pass ``context`` via ``functools.partial`` for a custom TLS setup."""
    req = urllib.request.Request(  # noqa: S310 - the client accepts only http(s) base URLs
        request.url, data=request.body, headers=dict(request.headers), method=request.method
    )
    try:
        with urllib.request.urlopen(req, timeout=request.timeout, context=context) as res:  # noqa: S310
            return HttpResponse(res.status, res.read(), dict(res.headers.items()))
    except urllib.error.HTTPError as error:  # any non-2xx status still carries its body
        with error:
            return HttpResponse(error.code, error.read(), dict(error.headers.items()))


class OnlineProxy:
    """OnlineProxy API client.

    >>> client = OnlineProxy("your-token")
    >>> client.client.balance()  # doctest: +SKIP
    {'balance': '97.50'}
    """

    client: ClientApi
    """Client API (``client/v1``): balance, tariffs, buying one proxy, managing proxies, rotation."""
    sale: SaleApi
    """Catalog and purchases (``v1/sale``, ``v1/deferred-orders``)."""
    orders: OrdersApi
    """Bought orders (``v1/orders``, ``v1/proxy-recoveries``)."""
    account: AccountApi
    """Balances and configuration (``v1/user``, ``v1/config``)."""

    def __init__(
        self,
        api_key: Optional[str] = None,
        *,
        base_url: str = DEFAULT_BASE_URL,
        lang: Optional[str] = None,
        timeout: float = DEFAULT_TIMEOUT,
        transport: Optional[Transport] = None,
    ) -> None:
        """
        :param api_key: API token (``<id>|<secret>``), sent as ``Authorization: Bearer <api_key>``. Not needed for
            ``client.rotate``, ``sale.catalog``, ``sale.countries``.
        :param base_url: API root; the client appends ``client/v1/...`` or ``v1/...``. Trailing slash optional.
        :param lang: Language of server messages (``lang`` query parameter), e.g. ``en``, ``ru``. Sent only when set.
        :param timeout: Per-request timeout, seconds.
        :param transport: Sends the HTTP requests. Default: :func:`urllib_transport`.
        """
        if urllib.parse.urlsplit(base_url).scheme not in ("http", "https"):
            raise ValueError(f"base_url must be an http(s) URL, got {base_url!r}")
        self._api_key = api_key or None
        self._base_url = base_url if base_url.endswith("/") else base_url + "/"
        self._lang = lang or None
        self._timeout = timeout
        self._transport: Transport = transport or urllib_transport

        self.client = ClientApi(self._request)
        self.sale = SaleApi(self._request)
        self.orders = OrdersApi(self._request, self._download)
        self.account = AccountApi(self._request)

    def _request(
        self,
        method: Method,
        path: str,
        *,
        query: Optional[Mapping[str, QueryValue]] = None,
        body: Optional[Mapping[str, Any]] = None,
        auth: bool = True,
    ) -> Any:
        """Send one request and return the parsed JSON body (``None`` for 204)."""
        response = self._send(method, path, query, body, auth)
        if response.status == 204:
            return None
        data = _parse_json(response)
        if not 200 <= response.status < 300:
            raise _to_api_error(response, data)
        # Billing quirk: HTTP 200 {"error": "Payment not found!"} instead of an error status.
        if isinstance(data, dict) and isinstance(data.get("error"), str) and set(data) <= {"error", "message"}:
            raise ApiError(response.status, data["error"], {}, data)
        return data

    def _download(self, path: str) -> VpnConfig:
        """GET a file answer: its content type, file name and bytes."""
        response = self._send("GET", path, None, None, True)
        if not 200 <= response.status < 300:
            raise _to_api_error(response, _parse_json(response))
        disposition = _header(response.headers, "content-disposition") or ""
        match = re.search(r"filename\*?=(?:UTF-8'')?\"?([^\";]+)\"?", disposition, re.I)
        content_type = (_header(response.headers, "content-type") or "application/octet-stream").split(";")[0]
        return {
            "content_type": content_type.strip(),
            "filename": match.group(1) if match else None,
            "bytes": response.body,
        }

    def _send(
        self,
        method: Method,
        path: str,
        query: Optional[Mapping[str, QueryValue]],
        body: Optional[Mapping[str, Any]],
        auth: bool,
    ) -> HttpResponse:
        pairs: List[Tuple[str, str]] = []
        for key, value in {**(query or {}), "lang": self._lang}.items():
            _encode(key, value, pairs)
        url = self._base_url + path + ("?" + urllib.parse.urlencode(pairs) if pairs else "")

        headers = {"Accept": "application/json", "User-Agent": f"onlineproxy-python-api/{__version__}"}
        if auth and self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        data: Optional[bytes] = None
        if body is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(body).encode()

        try:
            return self._transport(HttpRequest(method, url, headers, data, self._timeout))
        except (OSError, http.client.HTTPException) as error:
            if _is_timeout(error):
                raise TransportError(f"Request timed out after {self._timeout:g} s") from error
            raise TransportError(f"Network error: {error}") from error


def _parse_json(response: HttpResponse) -> Any:
    text = response.body.decode("utf-8", "replace")
    try:
        return json.loads(text)
    except ValueError:
        raise TransportError(
            f"HTTP {response.status}: response is not JSON", response.status, text[:_BODY_EXCERPT]
        ) from None


def _to_api_error(response: HttpResponse, data: Any) -> ApiError:
    """Non-2xx JSON answer -> the error class of its status."""
    status = response.status
    body: Dict[str, Any] = data if isinstance(data, dict) else {}
    message = body.get("message")
    message = message if isinstance(message, str) and message else _REASONS.get(status, f"HTTP {status}")
    errors = body.get("errors")
    errors = errors if isinstance(errors, dict) else {}
    if status in (401, 403):
        return AuthError(status, message, errors, data)
    if status == 456:
        return BannedError(status, message, errors, data)
    if status == 404:
        return NotFoundError(status, message, errors, data)
    if status == 422:
        return ValidationError(status, message, errors, data)
    if status == 429:
        header = (_header(response.headers, "retry-after") or "").strip()
        return RateLimitError(status, message, errors, data, int(header) if header.isdigit() else None)
    return ApiError(status, message, errors, data)


_REASONS: Mapping[int, str] = {
    400: "Bad Request",
    401: "Unauthorized",
    403: "Forbidden",
    404: "Not Found",
    422: "Unprocessable Entity",
    429: "Too Many Requests",
    456: "Banned",
    500: "Internal Server Error",
    502: "Bad Gateway",
    503: "Service Unavailable",
}


def _header(headers: Mapping[str, str], name: str) -> Optional[str]:
    return next((v for k, v in headers.items() if k.lower() == name), None)


def _encode(key: str, value: Any, out: List[Tuple[str, str]]) -> None:
    """Appends ``key=value`` pairs: booleans ``1``/``0``, sequences ``key[]``, mappings ``key[sub]``; empty values
    are omitted."""
    if value is None or value == "":
        return
    if isinstance(value, bool):
        out.append((key, "1" if value else "0"))
    elif isinstance(value, (str, int, float)):
        out.append((key, str(value)))
    elif isinstance(value, Mapping):
        for sub, v in value.items():
            _encode(f"{key}[{sub}]", v, out)
    else:
        out.extend((f"{key}[]", str(item)) for item in value)


def _is_timeout(error: BaseException) -> bool:
    if isinstance(error, urllib.error.URLError) and isinstance(error.reason, BaseException):
        error = error.reason
    return isinstance(error, (socket.timeout, TimeoutError))
