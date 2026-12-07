"""State of the mock backend. :class:`MockState` is the single owner of everything the fake API remembers:
balance, offers, orders (= proxies) with their rotation times and fingerprints, recoveries, deferred orders,
subscriptions, feedback, the failure queue, the request log, the id counter and the clock. Handlers
(``_handlers.py``) read and change it only through this object.

Deterministic: ids, logins, ports and rotation tokens come from one counter; time is a fixed epoch moved only by
``advance_clock``. Money is kept in integer cents.
"""

from __future__ import annotations

import copy
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Sequence, TypedDict, Union

from ..models import Protocol, ProxyType


class _MockOfferRequired(TypedDict):
    country: str
    """ISO 3166-1 alpha-2."""
    type: ProxyType
    operator: str
    city: str
    protocol: List[Protocol]
    prices: Dict[int, str]
    """Period (days) -> price of one proxy, ``"2.50"``."""
    stock: int


class MockOffer(_MockOfferRequired, total=False):
    """What the mock sells: one offer per country and type."""

    region: str
    """Default: the city."""
    city_rotation: bool
    """Server rotation within the city. Default ``True`` for private, ``False`` for shared."""


@dataclass
class MockOrder:
    """A bought proxy (order) as the mock stores it. Times are seconds since the Unix epoch."""

    id: int
    proxy_id: int
    country: str
    region: str
    city: str
    operator: str
    type: ProxyType
    protocol: Protocol
    protocols: List[Protocol]
    login: str
    password: str
    host: str
    port: int
    token: str
    """64 characters."""
    city_rotation: bool
    rotate_ip_freq: int
    rotate_city_freq: int
    fingerprint: Optional[str]
    price: int
    """Cents."""
    period: int
    periods: List[int]
    """Periods of the offer, for ``prolong_period`` validation."""
    prolong_period: Optional[int]
    batch_order_id: Optional[int]
    start_at: int
    stop_at: int
    updated_at: int
    rotated_by_token_at: Optional[int] = None
    """Last ``rotate?token=`` (120 s window)."""
    rotated_by_order_at: Optional[int] = None
    """Last ``orders/{id}/rotate`` (60 s window)."""
    rotated_city_at: Optional[int] = None
    """Last ``rotate-city`` (180 s window)."""
    protocol_changes: int = 0


@dataclass(frozen=True)
class MockRequest:
    """One request the mock received."""

    method: str
    path: str
    """Path relative to ``/api/``, e.g. ``client/v1/balance``, ``v1/sale/pools``."""
    query: Dict[str, Union[str, List[str]]]
    """Query as sent: repeated keys (``geo_country[]``) become lists."""
    body: Any = None
    """Parsed JSON body, ``None`` without one."""
    headers: Dict[str, str] = field(default_factory=dict)
    """Request headers, lowercase names."""


@dataclass(frozen=True)
class MockFailure:
    """A queued failure: the next matching request answers ``status`` with ``body``, or a non-JSON body when
    ``transport``."""

    path: Optional[str]
    status: int
    body: Any = None
    transport: bool = False


@dataclass
class MockRecovery:
    id: int
    order_id: int
    replace_allowed: bool
    at: int


@dataclass
class MockFeedback:
    id: int
    order_id: int
    rating: Optional[bool]
    review: Optional[str]
    created_at: int
    updated_at: int


@dataclass
class MockDeferred:
    id: int
    filters: Dict[str, Any]
    period: int
    price: int
    proxy_id: Optional[int]
    at: int


@dataclass
class MockSubscription:
    id: int
    email: str
    filters: Dict[str, Any]
    period: Optional[int]
    at: int


MOCK_USER_ID = 1
PERIODS: Sequence[int] = (1, 7, 14, 30)
FINGERPRINTS: Sequence[str] = ("Windows 7", "Windows", "Linux", "MacOS X", "Android", "iOS (low speed!)")
EPOCH = 1_767_225_600
"""2026-01-01T00:00:00Z in seconds."""

DEFAULT_OFFERS: Sequence[MockOffer] = (
    {
        "country": "DE",
        "type": "private",
        "operator": "Vodafone",
        "city": "Berlin",
        "region": "Land Berlin",
        "protocol": ["http", "socks5"],
        "prices": {1: "2.50", 7: "12.00", 30: "40.00"},
        "stock": 5,
    },
    {
        "country": "US",
        "type": "shared",
        "operator": "Verizon",
        "city": "New York",
        "region": "New York",
        "protocol": ["http", "socks5"],
        "prices": {1: "0.90", 7: "5.00", 30: "18.00"},
        "stock": 5,
    },
)

_MONEY = re.compile(r"(-?)(\d+)(?:\.(\d{1,2}))?")


def to_cents(money: Any) -> Optional[int]:
    """``"2.50"`` -> 250. Only plain decimals with at most 2 fraction digits; anything else is ``None``."""
    if not isinstance(money, str):
        return None
    m = _MONEY.fullmatch(money)
    if not m:
        return None
    cents = int(m.group(2)) * 100 + int((m.group(3) or "").ljust(2, "0"))
    return -cents if m.group(1) else cents


def from_cents(cents: int) -> str:
    """250 -> ``"2.50"``."""
    sign = "-" if cents < 0 else ""
    whole, part = divmod(abs(cents), 100)
    return f"{sign}{whole}.{part:02d}"


def iso(seconds: int) -> str:
    """``YYYY-MM-DDTHH:MM:SS.000000Z``, the form the backend sends."""
    return datetime.fromtimestamp(seconds, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000000Z")


def parse_clock(value: Union[datetime, str]) -> int:
    """A start time: an aware ``datetime`` or an ISO-8601 string (naive means UTC). ``TypeError`` otherwise."""
    try:
        when = value if isinstance(value, datetime) else datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (AttributeError, ValueError):
        raise TypeError(f"MockOnlineProxy: invalid clock {value!r}") from None
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return int(when.timestamp())


class MockState:
    """Everything the fake backend remembers. One instance per :class:`~onlineproxy.MockOnlineProxy`."""

    def __init__(
        self,
        *,
        api_key: str,
        balance: str,
        offers: Optional[Sequence[MockOffer]],
        clock: Union[datetime, str, None],
    ) -> None:
        self.api_key = api_key
        start = to_cents(balance)
        if start is None:
            raise TypeError(f"MockOnlineProxy: balance must be a decimal string, got {balance!r}")
        self._start_balance = start
        self._start_offers: List[MockOffer] = copy.deepcopy(list(DEFAULT_OFFERS if offers is None else offers))
        self._start_clock = EPOCH if clock is None else parse_clock(clock)

        self.balance = 0
        """Cents."""
        self.offers: List[MockOffer] = []
        self.orders: Dict[int, MockOrder] = {}
        self.recoveries: Dict[int, MockRecovery] = {}
        self.feedback: Dict[int, MockFeedback] = {}
        """Order id -> feedback."""
        self.deferred: List[MockDeferred] = []
        self.subscriptions: List[MockSubscription] = []
        self.requests: List[MockRequest] = []
        self.failures: List[MockFailure] = []
        self.seq = 0
        """Source of every id, login, port and token."""
        self.now = 0
        """Seconds since the Unix epoch."""
        self.reset()

    def reset(self) -> None:
        self.balance = self._start_balance
        self.offers = copy.deepcopy(self._start_offers)
        self.orders = {}
        self.recoveries = {}
        self.feedback = {}
        self.deferred = []
        self.subscriptions = []
        self.requests = []
        self.failures = []
        self.seq = 0
        self.now = self._start_clock

    def next_id(self) -> int:
        self.seq += 1
        return self.seq

    def take_failure(self, path: str) -> Optional[MockFailure]:
        """Remove and return the first queued failure that applies to ``path``."""
        for i, failure in enumerate(self.failures):
            if failure.path is None or failure.path == path:
                return self.failures.pop(i)
        return None

    def active(self, order: MockOrder) -> bool:
        """Whether the order is running now (started, not expired)."""
        return order.stop_at > self.now

    def buy(
        self,
        offer: MockOffer,
        period: int,
        price: int,
        protocol: Optional[Protocol] = None,
        batch_order_id: Optional[int] = None,
    ) -> MockOrder:
        """Buy one proxy of ``offer`` for ``period`` at ``price`` cents: stock -1, balance -price."""
        id_ = self.next_id()
        offer["stock"] -= 1
        self.balance -= price
        order = MockOrder(
            id=id_,
            proxy_id=10_000 + id_,
            country=offer["country"],
            region=offer.get("region", offer["city"]),
            city=offer["city"],
            operator=offer["operator"],
            type=offer["type"],
            protocol=protocol or (offer["protocol"][0] if offer["protocol"] else "http"),
            protocols=list(offer["protocol"]),
            login=f"user{id_}",
            password=f"pass{id_}",
            host=f"proxy{id_}.mock.invalid",
            port=10_000 + id_,
            token="t" + str(id_).rjust(63, "0"),
            city_rotation=offer.get("city_rotation", offer["type"] == "private"),
            rotate_ip_freq=0,
            rotate_city_freq=0,
            fingerprint=None,
            price=price,
            period=period,
            periods=[p for p in PERIODS if p in offer["prices"]],
            prolong_period=None,
            batch_order_id=batch_order_id,
            start_at=self.now,
            stop_at=self.now + period * 86_400,
            updated_at=self.now,
        )
        self.orders[id_] = order
        return order
