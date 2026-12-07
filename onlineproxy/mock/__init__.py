"""In-process fake OnlineProxy API for tests: :class:`MockOnlineProxy`."""

from __future__ import annotations

import copy
import json
from datetime import datetime
from typing import Dict, List, Optional, Sequence, Union
from urllib.parse import parse_qsl, urlsplit

from ..client import DEFAULT_TIMEOUT, HttpRequest, HttpResponse, OnlineProxy
from ..models import ProxyType
from ._handlers import ROUTES, Reply, default_body
from ._state import MockFailure, MockOffer, MockOrder, MockRequest, MockState, from_cents, to_cents

__all__ = ["MOCK_BASE_URL", "MockOffer", "MockOnlineProxy", "MockOrder", "MockRequest"]

MOCK_BASE_URL = "https://mock.onlineproxy.invalid/api/"
"""Base URL of clients made by :meth:`MockOnlineProxy.client`. Never contacted: the mock answers in-process."""


class MockOnlineProxy:
    """In-process fake OnlineProxy API for tests: no network, no token, no money. Time stands still unless
    :meth:`advance_clock` moves it.

    It is a transport (:attr:`transport`) that answers like the real backend; :meth:`client` returns a normal
    :class:`~onlineproxy.OnlineProxy` wired to it. Control helpers change stock, balance and time, queue failures and
    expose the state.

    >>> mock = MockOnlineProxy(balance="10.00")
    >>> client = mock.client()
    >>> tariff = client.client.tariffs({"geo_country": ["DE"]})[0]
    >>> proxy = client.client.order(filters={"geo_country": ["DE"]}, period=tariff["period"], price=tariff["price"])
    >>> mock.balance()
    '7.50'
    """

    def __init__(
        self,
        *,
        api_key: str = "mock-key",
        balance: str = "100.00",
        offers: Optional[Sequence[MockOffer]] = None,
        clock: Union[datetime, str, None] = None,
    ) -> None:
        """
        :param api_key: Token the mock accepts as ``Authorization: Bearer <api_key>``.
        :param balance: Starting balance, USD, a decimal string.
        :param offers: What is on sale; replaces the defaults (DE private, US shared).
        :param clock: Start of the mock clock (an aware ``datetime`` or ISO-8601; naive = UTC). Default
            ``2026-01-01T00:00:00Z``. Moves only with :meth:`advance_clock`.
        """
        self._state = MockState(api_key=api_key, balance=balance, offers=offers, clock=clock)

    def client(
        self,
        *,
        api_key: Optional[str] = None,
        base_url: str = MOCK_BASE_URL,
        lang: Optional[str] = None,
        timeout: float = DEFAULT_TIMEOUT,
    ) -> OnlineProxy:
        """A normal client wired to the mock. ``api_key`` defaults to the mock's token; pass another one (``""`` for
        none) to test a wrong one."""
        key = self._state.api_key if api_key is None else api_key
        return OnlineProxy(key, base_url=base_url, lang=lang, timeout=timeout, transport=self.transport)

    def transport(self, request: HttpRequest) -> HttpResponse:
        """The fake transport; pass ``transport=mock.transport`` when you build the client yourself. Any base URL
        works."""
        url = urlsplit(request.url)
        at = url.path.find("/api/")
        query: Dict[str, Union[str, List[str]]] = {}
        for key, value in parse_qsl(url.query, keep_blank_values=True):
            if key.endswith("[]"):
                prev = query.get(key)
                query[key] = [*([] if prev is None else prev if isinstance(prev, list) else [prev]), value]
            else:
                query[key] = value
        headers = {k.lower(): v for k, v in request.headers.items()}
        req = MockRequest(
            method=request.method.upper(),
            path=url.path.lstrip("/") if at < 0 else url.path[at + 5 :],
            query=query,
            body=None if request.body is None else json.loads(request.body),
            headers=headers,
        )
        state = self._state
        state.requests.append(req)

        failure = state.take_failure(req.path)
        if failure is not None and failure.transport:
            return _html(failure.status, "Mock transport failure")
        if failure is not None:
            extra = {"Retry-After": "60"} if failure.status == 429 else {}
            body = default_body(failure.status) if failure.body is None else failure.body
            return _respond(Reply(failure.status, body, headers=extra))

        known = False
        for route in ROUTES:
            match = route.pattern.fullmatch(req.path)
            if not match:
                continue
            known = True
            if req.method not in route.methods:
                continue
            if not route.public and headers.get("authorization") != f"Bearer {state.api_key}":
                return _respond(Reply(401, {"message": "Unauthenticated."}))
            return _respond(route.handler(state, req, tuple(int(g) for g in match.groups())))
        if known:
            return _respond(Reply(405, {"message": "The method is not supported for this route."}))
        return _html(404, "Not Found")

    def set_balance(self, amount: str) -> None:
        """Set the balance, USD (``"5.00"``)."""
        cents = to_cents(amount)
        if cents is None:
            raise TypeError(f"MockOnlineProxy: amount must be a decimal string, got {amount!r}")
        self._state.balance = cents

    def balance(self) -> str:
        """The balance, USD, as ``client.balance()`` reports it."""
        return from_cents(self._state.balance)

    def add_offer(self, offer: MockOffer) -> None:
        """Put an offer on sale."""
        self._state.offers.append(copy.deepcopy(offer))

    def set_stock(self, country: str, type: ProxyType, n: int) -> None:
        """Set the stock of the offer of ``country`` and ``type``. Raises ``ValueError`` when there is none."""
        offer = next((o for o in self._state.offers if o["country"] == country and o["type"] == type), None)
        if offer is None:
            raise ValueError(f"MockOnlineProxy: no offer {country}/{type}")
        offer["stock"] = n

    def advance_clock(self, seconds: float) -> None:
        """Move the clock forward: cooldowns run down and orders expire."""
        if not seconds >= 0:
            raise ValueError("MockOnlineProxy: advance_clock needs seconds >= 0")
        self._state.now += int(seconds)

    def expire(self, order_id: int) -> None:
        """The order ends now: it moves to ``proxies(expired=True)`` and its operations answer 400."""
        order = self._state.orders.get(order_id)
        if order is None:
            raise ValueError(f"MockOnlineProxy: no order {order_id}")
        order.stop_at = self._state.now

    def fail_next(self, status: int, body: object = None, *, path: Optional[str] = None) -> None:
        """The next request (to ``path`` only, relative to ``/api/``, e.g. ``client/v1/order``, when given) answers
        ``status`` with ``body``. Default bodies: ``{"message": ...}`` per status, ``{message, errors: {}}`` for 422;
        429 adds ``Retry-After: 60``. ``fail_next(200, {"error": "WARNING_LOW_BALANCE"})`` reproduces the billing
        quirk."""
        self._state.failures.append(MockFailure(path, status, body))

    def fail_next_transport(self, *, status: int = 502, path: Optional[str] = None) -> None:
        """The next request (to ``path`` only, when given) fails at transport level: a non-JSON body with HTTP
        ``status``."""
        self._state.failures.append(MockFailure(path, status, transport=True))

    def orders(self) -> List[MockOrder]:
        """Bought orders, oldest first (copies)."""
        return copy.deepcopy(list(self._state.orders.values()))

    @property
    def requests(self) -> List[MockRequest]:
        """Every request received, in order (a copy of the log)."""
        return list(self._state.requests)

    def reset(self) -> None:
        """Back to the constructor's state: balance, offers, clock; no orders, logs or failures."""
        self._state.reset()


def _respond(reply: Reply) -> HttpResponse:
    headers = dict(reply.headers or {})
    if reply.status == 204:
        return HttpResponse(204, b"", headers)
    if reply.text is not None:
        return HttpResponse(reply.status, reply.text.encode(), headers)
    return HttpResponse(reply.status, json.dumps(reply.json).encode(), {"Content-Type": "application/json", **headers})


def _html(status: int, body: str) -> HttpResponse:
    return HttpResponse(status, f"<html><body>{status} {body}</body></html>".encode(), {"Content-Type": "text/html"})
