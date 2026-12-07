"""Wire types.

They mirror the schemas of the OnlineProxy OpenAPI specs (``client-v1.yml``, ``public-v1.yml``): snake_case field
names as sent by the server, nullability and enums as specified. Money stays a decimal string (``"2.50"``), dates
stay ISO-8601 strings. One client-side normalisation: the lists of ``client.filters()``, which the server may send
as objects with numeric keys, become lists. ``{"data": ...}`` wrappers of ``api/v1`` are removed, except for the
paginated ``orders.list()``.

Inputs use the same snake_case keys: filters are ``{"geo_country": ["DE"], "type": ["private"], ...}``.
"""

from __future__ import annotations

from typing import Any, List, Literal, Optional, TypedDict, Union

# ----- shared -----

Money = str
"""Decimal string with 2 fraction digits, USD, e.g. ``"2.50"``."""
ProxyType = Literal["private", "shared"]
Protocol = Literal["http", "socks5"]
Period = Literal[1, 7, 14, 30]
"""Rental period in days."""
CityRotationFreq = Literal[0, 2, 8, 12, 24]
"""City rotation frequency, hours; ``0`` - off."""


class ProxyFilter(TypedDict, total=False):
    """Proxy filters. Every list: absent or empty = any value."""

    geo_country: List[str]
    """Countries, uppercase ISO 3166-1 alpha-2."""
    geo_region: List[str]
    geo_city: List[str]
    geo_operator: List[str]
    """Mobile operator names."""
    type: List[ProxyType]
    protocol: List[Protocol]


class OrderFilter(ProxyFilter, total=False):
    """Filters of a purchase: :class:`ProxyFilter` plus ``city_rotation`` (``True`` - only proxies with it)."""

    city_rotation: bool


class _OfferFilterRequired(TypedDict):
    type: ProxyType
    """A single value here."""


class OfferFilter(_OfferFilterRequired, total=False):
    """Filters of ``sale.offer``: ``type`` is a single required value there."""

    geo_country: List[str]
    geo_region: List[str]
    geo_city: List[str]
    geo_operator: List[str]
    protocol: List[Protocol]
    city_rotation: bool


class FilterCity(TypedDict):
    geo_city: str
    geo_country: str


class FilterOperator(TypedDict):
    geo_operator: str
    geo_country: str


# ----- client (Client API) -----


class Balance(TypedDict):
    balance: Money
    """Balance in USD; negative when below zero."""


class AvailableFilters(TypedDict):
    """``client.filters()``: lists normalized (the server may send objects with numeric keys)."""

    geo_country: List[Optional[str]]
    """May contain ``None`` (a device without a country)."""
    geo_region: List[Optional[str]]
    """May contain ``None`` (a device without a region)."""
    geo_city: List[FilterCity]
    geo_operator: List[FilterOperator]
    type: List[ProxyType]
    protocol: List[Protocol]


class Tariff(TypedDict):
    period: int
    price: Money
    """Minimum price for the period: pass it unchanged to ``client.order``."""


class Proxy(TypedDict):
    """A purchased proxy (Client API ``ProxyResource``)."""

    id: int
    login: Optional[str]
    password: Optional[str]
    protocol: Protocol
    host: str
    port: int
    geo_country: str
    geo_city: Optional[str]
    geo_operator: Optional[str]
    private: bool
    rotate_ip_url: Optional[str]
    """``/rotate`` URL with the proxy token; ``None`` when IP rotation on demand is not supported. Keep it secret."""
    rotate_ip_freq: int
    """Automatic IP rotation, minutes (0-60); ``0`` - off."""
    rotate_ip_freq_options: Optional[List[int]]
    """Fixed intervals enforced by the provider; ``None`` when configurable via ``rotate_ip_freq`` or unsupported."""
    city_rotation: bool
    rotate_city_freq: CityRotationFreq
    start_at: str
    stop_at: str


class FingerprintProfiles(TypedDict):
    profiles: List[str]
    """Values accepted by ``set_fingerprint``."""
    current: Optional[str]
    """``None`` - the provider default."""


# ----- sale -----


class CatalogTypePrice(TypedDict):
    type: ProxyType
    price: Optional[Money]
    """``None`` - not in stock."""


class CatalogPeriod(TypedDict):
    period: Literal[1, 7, 30]
    types: List[CatalogTypePrice]


class CatalogItem(TypedDict):
    country: str
    types: List[CatalogTypePrice]
    """``shared``, then ``private``."""
    periods: List[CatalogPeriod]
    """Periods 1, 7, 30 in this order."""


class PoolFilters(TypedDict):
    geo_country: str
    type: ProxyType


class Pool(TypedDict):
    filters: PoolFilters
    count: int
    """Proxies available at this price."""
    price: Money
    """Pass it unchanged to ``sale.order_many`` / ``sale.batch_order``."""
    period: Period


class OfferRotate(TypedDict):
    configurable: bool
    freq: Optional[List[int]]


class Offer(TypedDict):
    geo_city: List[str]
    geo_operator: List[str]
    rotate: Optional[OfferRotate]
    """``None`` when unknown."""
    network: List[Literal["3g", "4g", "5g"]]
    vpn: bool
    fingerprint_supported: bool


class SaleFilters(TypedDict):
    """Filters as the server stores them: every key present, empty list = any."""

    geo_country: List[str]
    geo_region: List[str]
    geo_city: List[str]
    geo_operator: List[str]
    type: List[ProxyType]
    protocol: List[Protocol]
    city_rotation: bool


BatchOrderStatus = Literal[
    "new", "in_progress", "success", "low_balance", "out_of_stock", "failed", "expired", "timeout"
]


class BatchOrder(TypedDict):
    id: int
    user_id: int
    filters: SaleFilters
    period: Period
    price: Money
    count: int
    status: BatchOrderStatus
    """Always ``new`` in the create response."""
    created_at: str
    updated_at: str


class Subscription(TypedDict):
    id: int
    user_id: int
    email: str
    filters: SaleFilters
    period: Optional[Period]
    check_at: Optional[str]
    satisfied_at: Optional[str]
    created_at: str
    updated_at: str


DeferredOrderStatus = Literal["new", "pending", "success", "missing", "low_balance", "failed", "expired"]


class DeferredOrder(TypedDict):
    id: int
    user_id: int
    payment_order_id: Optional[int]
    shop_user_id: Optional[int]
    proxy_id: Optional[int]
    filters: SaleFilters
    period: Period
    price: Money
    test_allow_real: bool
    status: DeferredOrderStatus
    order_id: Optional[int]
    created_at: str
    updated_at: str


# ----- orders -----

ProlongStatus = Literal["success", "low_balance", "missing", "out_of_stock", "failed"]


class Order(TypedDict):
    """An order (``OrderResource``)."""

    id: int
    proxy_id: int
    user_id: int
    login: str
    password: str
    protocol: Protocol
    host: str
    port: int
    ip_version: Literal["IPv4", "IPv6"]
    private: bool
    geo_country: str
    geo_region: Optional[str]
    geo_city: Optional[str]
    geo_operator: Optional[str]
    rotate_ip_token: Optional[str]
    """``None`` unless the order supports configurable IP rotation."""
    rotate_ip_freq: int
    ip_rotated_at: Optional[str]
    city_rotation: bool
    rotate_city_freq: CityRotationFreq
    city_rotated_at: Optional[str]
    credentials_changed_at: Optional[str]
    credentials_change_seen_at: Optional[str]
    fingerprint: Optional[str]
    price: Money
    fee: Money
    income: Money
    bonus: Optional[Money]
    prolong_period: Optional[int]
    """Auto-renewal period, days; ``None`` - off."""
    prolong_status: Optional[ProlongStatus]
    prolong_order_id: Optional[int]
    period: int
    batch_order_id: Optional[int]
    stop_at: str
    created_at: Optional[str]
    updated_at: Optional[str]


class BonusTransaction(TypedDict):
    id: int
    bonus_id: int
    type: Literal["credit", "debit"]
    kind: Literal["order"]
    amount: Money
    before: Money
    after: Money
    order_id: int
    created_at: str
    """``Y-m-d H:i:s`` in UTC+3, not ISO-8601."""


class Cashback(TypedDict):
    id: int
    order_id: int
    percent: Optional[float]
    refund: Money
    write_off: Money
    user_id: Optional[int]
    created_at: Optional[str]
    updated_at: Optional[str]


class OrderProxyRef(TypedDict):
    id: int
    hostname: Optional[str]


class BuyerOrder(Order):
    """An order of ``orders.list()``: :class:`Order` plus loaded relations."""

    proxy: OrderProxyRef
    cashback: Optional[Cashback]
    debit_bonus_transaction: Optional[BonusTransaction]
    credit_bonus_transaction: Optional[BonusTransaction]


class PageLinks(TypedDict):
    first: str
    last: str
    prev: Optional[str]
    next: Optional[str]


class _PageMetaLinkRequired(TypedDict):
    url: Optional[str]
    label: str
    active: bool


class PageMetaLink(_PageMetaLinkRequired, total=False):
    page: Optional[int]


# `from` is a keyword: functional syntax.
PageMeta = TypedDict(
    "PageMeta",
    {
        "current_page": int,
        "from": Optional[int],
        "last_page": int,
        "links": List[PageMetaLink],
        "path": str,
        "per_page": int,
        "to": Optional[int],
        "total": int,
    },
)
"""Laravel paginator meta; ``from`` and ``to`` are ``None`` on an empty page."""


class Page(TypedDict):
    """Laravel paginator of ``orders.list()``."""

    data: List[BuyerOrder]
    links: PageLinks
    meta: PageMeta


class OrderRotation(TypedDict):
    rotate_ip_available_in: int
    """Seconds until the next rotation is allowed."""


class Credentials(TypedDict):
    protocol: Protocol
    host: str
    port: int
    login: str
    password: str


class ExternalIp(TypedDict):
    ip: str
    """IPv4 or IPv6."""


class VpnConfig(TypedDict):
    """A downloaded VPN configuration."""

    content_type: str
    """``text/plain`` (``.ovpn``) or ``application/zip``."""
    filename: Optional[str]
    """From ``Content-Disposition``, e.g. ``config.ovpn``; ``None`` when absent."""
    bytes: bytes


StrChange = TypedDict("StrChange", {"from": str, "to": str})
IntChange = TypedDict("IntChange", {"from": int, "to": int})


class ProtocolChanges(TypedDict, total=False):
    """Changed attributes; apply the ``to`` values. Unchanged ones are absent."""

    protocol: StrChange
    login: StrChange
    password: StrChange
    host: StrChange
    port: IntChange
    proxy_id: IntChange


class ProtocolChange(TypedDict):
    id: int
    order_id: int
    changes: ProtocolChanges
    created_at: str
    updated_at: str


class ReplaceChanges(TypedDict, total=False):
    login: StrChange
    password: StrChange
    host: StrChange
    port: IntChange


class ProxyRecovery(TypedDict):
    id: int
    order_id: int
    replace_allowed: bool
    state: Literal["new", "precheck", "reboot", "postcheck", "replace"]
    precheck: Optional[bool]
    reboot: Optional[Literal["success", "throttle", "fail"]]
    postcheck: Optional[bool]
    replace: Optional[Literal["equipment", "proxy", "out_of_stock"]]
    replace_changes: Union[ReplaceChanges, List[Any], None]
    """``None`` unless replaced; ``[]`` when nothing changed."""
    status: Optional[Literal["success", "fail", "expired"]]
    """``None`` while in progress."""
    ticket_id: Optional[int]
    available_in: int
    """Seconds until the next recovery is allowed."""
    created_at: Optional[str]
    updated_at: Optional[str]


class Feedback(TypedDict):
    id: int
    order_id: int
    rating: Optional[bool]
    review: Optional[str]
    created_at: str
    updated_at: str


# ----- account -----


class Payment(TypedDict):
    """Money balance record. Amounts are JSON numbers here (the API's exception)."""

    id: int
    id_user: int
    spent: float
    income_usd: float
    income_now: float
    created_at: Optional[str]
    updated_at: Optional[str]
    balance: float


class Bonus(TypedDict):
    id: int
    user_id: int
    balance: Money
    created_at: Optional[str]
    updated_at: Optional[str]


class Balances(TypedDict):
    payment: Optional[Payment]
    """``None`` if the user has no balance record."""
    bonus: Optional[Bonus]
    """``None`` until the first bonus."""


class BalanceCheck(TypedDict):
    enough: bool
    lack: Money
    bonus_usage: Money
    bonus_left: Money
    bonus_credit: Money
    balance_usage: Money
    balance_left: Money


class Fee(TypedDict):
    percent: float
    """Percent of the buyer price (a number)."""
    min: Money
    """Minimum fee and minimum price of one proxy."""
