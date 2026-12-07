"""The mock's routes: method + path (relative to ``/api/``) -> handler. A handler gets the state, the request and
the path parameters and returns the HTTP answer the real backend would send. Shapes follow ``openapi/*.yml`` and the
live captures; behaviour follows ``CONVENTIONS.md`` "Backend facts". Auth, queued failures and unknown routes are
the transport's job (``MockOnlineProxy``), not the handlers'.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Pattern, Sequence, Tuple, TypeVar

from ._state import (
    FINGERPRINTS,
    MOCK_USER_ID,
    PERIODS,
    MockDeferred,
    MockFeedback,
    MockOffer,
    MockOrder,
    MockRecovery,
    MockRequest,
    MockState,
    MockSubscription,
    from_cents,
    iso,
    to_cents,
)

_NO_JSON = object()


@dataclass(frozen=True)
class Reply:
    status: int
    json: Any = _NO_JSON
    """JSON body; absent for 204 and for ``text``."""
    text: Optional[str] = None
    """Non-JSON body (vpn-config)."""
    headers: Optional[Mapping[str, str]] = None

    @property
    def has_json(self) -> bool:
        return self.json is not _NO_JSON


Handler = Callable[[MockState, MockRequest, Tuple[int, ...]], Reply]
Errors = Dict[str, List[str]]
WireFilter = Dict[str, Any]
"""Wire filters, as in request bodies (``geo_country``, ..., ``city_rotation``)."""


@dataclass(frozen=True)
class Route:
    methods: Tuple[str, ...]
    pattern: Pattern[str]
    handler: Handler
    public: bool = False
    """Answers without a bearer token."""


LIST_KEYS = ("geo_country", "geo_region", "geo_city", "geo_operator", "type", "protocol")
CITY_FREQS = (0, 2, 8, 12, 24)
MIN_PRICE = 30
FEE_PERCENT = 30
PER_PAGE = 15
SITE = "https://onlineproxy.io/api/"
MAX_SUBSCRIPTIONS = 25
BOOL_TRUE = ("1", "true", "on", "yes")
BOOL_ANY = (*BOOL_TRUE, "0", "false", "off", "no")

# ----- replies -----


def ok(json: Any, status: int = 200) -> Reply:
    return Reply(status, json)


def fail(status: int, message: str, headers: Optional[Mapping[str, str]] = None) -> Reply:
    return Reply(status, {"message": message}, headers=headers)


def not_found(model: str = "Order") -> Reply:
    return fail(404, f"{model} not found.")


def invalid(errors: Errors) -> Reply:
    """422 in Laravel's shape: ``message`` is the first error plus "(and N more errors)"."""
    messages = [m for ms in errors.values() for m in ms]
    more = len(messages) - 1
    if more > 0:
        message = f"{messages[0]} (and {more} more error{'s' if more > 1 else ''})"
    else:
        message = messages[0] if messages else "The given data was invalid."
    return Reply(422, {"message": message, "errors": errors})


def cooldown(state: MockState, last: Optional[int], window: int) -> Optional[Reply]:
    """429 for a per-proxy cooldown: remaining seconds in the message and ``Retry-After``."""
    if last is None or state.now - last >= window:
        return None
    left = window - (state.now - last)
    return fail(429, f"Too many attempts. Try again in {left} seconds.", {"Retry-After": str(left)})


# ----- request reading -----


def body_of(req: MockRequest) -> Dict[str, Any]:
    return req.body if isinstance(req.body, dict) else {}


def qlist(req: MockRequest, key: str) -> List[str]:
    """Values of ``key[]`` in the query."""
    v = req.query.get(f"{key}[]")
    return [] if v is None else v if isinstance(v, list) else [v]


def qone(req: MockRequest, key: str) -> Optional[str]:
    v = req.query.get(key)
    return v[0] if isinstance(v, list) else v


def query_filter(req: MockRequest, prefix: str = "") -> WireFilter:
    f: WireFilter = {}
    for k in LIST_KEYS:
        values = qlist(req, f"{prefix}[{k}]" if prefix else k)
        if values:
            f[k] = values
    return f


def body_filter(body: Dict[str, Any], errors: Errors) -> WireFilter:
    """``filters`` of a JSON body: 422 errors when a list is not a list of strings."""
    raw = body.get("filters")
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        errors["filters"] = ["The filters field must be an array."]
        return {}
    f: WireFilter = {}
    for k in LIST_KEYS:
        v = raw.get(k)
        if v is None:
            continue
        if not isinstance(v, list) or any(not isinstance(x, str) for x in v):
            errors[f"filters.{k}"] = [f"The filters.{k} field must be an array."]
        elif v:
            f[k] = v
    if "city_rotation" in raw:
        v = raw["city_rotation"]
        if isinstance(v, bool):
            f["city_rotation"] = v
        elif _js_str(v) in BOOL_ANY:
            f["city_rotation"] = _js_str(v) in BOOL_TRUE
        else:
            errors["filters.city_rotation"] = ["The filters.city_rotation field must be true or false."]
    return f


def _js_str(value: Any) -> str:
    """``String(value)`` as JavaScript spells it (``null``, ``true``)."""
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def int_in(value: Any, allowed: Iterable[int]) -> Optional[int]:
    """Laravel's ``integer`` + ``in`` rule on a body or query value."""
    if isinstance(value, bool):
        return None
    if (isinstance(value, float) and value.is_integer()) or (isinstance(value, str) and re.fullmatch(r"-?\d+", value)):
        value = int(value)
    return value if isinstance(value, int) and value in allowed else None


def price(value: Any, errors: Errors) -> int:
    """A money string from the body (a JSON number is rejected) or the query: positive, <= 999999.99, cents."""
    if value is None or value == "":
        errors["price"] = ["The price field is required."]
        return 0
    cents = to_cents(value) if isinstance(value, str) and re.fullmatch(r"\d+(\.\d{1,2})?", value) else None
    if cents is None or cents <= 0 or cents > 99_999_999:
        errors["price"] = ["The price field format is invalid."]
        return 0
    return cents


def period(value: Any, errors: Errors, required: bool = True) -> Optional[int]:
    if value is None or value == "":
        if required:
            errors["period"] = ["The period field is required."]
        return None
    p = int_in(value, PERIODS)
    if p is None:
        errors["period"] = ["The selected period is invalid."]
    return p


# ----- catalog -----


def region_of(offer: MockOffer) -> str:
    return offer.get("region", offer["city"])


def matches(offer: MockOffer, f: WireFilter) -> bool:
    def has(key: str, value: str) -> bool:
        values = f.get(key)
        return not values or value in values

    protocols = f.get("protocol")
    city_rotation = offer.get("city_rotation", offer["type"] == "private")
    return (
        has("geo_country", offer["country"])
        and has("geo_region", region_of(offer))
        and has("geo_city", offer["city"])
        and has("geo_operator", offer["operator"])
        and has("type", offer["type"])
        and (not protocols or any(p in protocols for p in offer["protocol"]))
        and (not f.get("city_rotation") or city_rotation)
    )


def in_stock(state: MockState, f: WireFilter) -> List[MockOffer]:
    return [o for o in state.offers if o["stock"] > 0 and matches(o, f)]


def offer_price(offer: MockOffer, p: int) -> Optional[int]:
    return to_cents(offer["prices"].get(p))


def min_price(offers: Sequence[MockOffer], p: int) -> Optional[int]:
    """Minimum price of ``p`` among ``offers``, cents; ``None`` when none sells it."""
    prices = [c for c in (offer_price(o, p) for o in offers) if c is not None]
    return min(prices) if prices else None


T = TypeVar("T")


def unique(values: Iterable[T], key: Callable[[T], Any] = lambda v: v) -> List[T]:
    seen = set()
    out: List[T] = []
    for v in values:
        k = key(v)
        if k not in seen:
            seen.add(k)
            out.append(v)
    return out


def pick_protocol(offer: MockOffer, f: WireFilter) -> Any:
    """The protocol a purchase gets: the first one of the offer the filter allows."""
    allowed = f.get("protocol")
    return next((p for p in offer["protocol"] if not allowed or p in allowed), offer["protocol"][0])


def sale_filters(f: WireFilter) -> Dict[str, Any]:
    out: Dict[str, Any] = {k: list(f.get(k, [])) for k in LIST_KEYS}
    out["city_rotation"] = f.get("city_rotation", False)
    return out


# ----- views -----


def proxy_view(o: MockOrder) -> Dict[str, Any]:
    return {
        "id": o.id,
        "login": o.login,
        "password": o.password,
        "protocol": o.protocol,
        "host": o.host,
        "port": o.port,
        "geo_country": o.country,
        "geo_city": o.city,
        "geo_operator": o.operator,
        "private": o.type == "private",
        "rotate_ip_url": f"{SITE}client/v1/rotate?token={o.token}",
        "rotate_ip_freq": o.rotate_ip_freq,
        "rotate_ip_freq_options": None,
        "city_rotation": o.city_rotation,
        "rotate_city_freq": o.rotate_city_freq,
        "start_at": iso(o.start_at),
        "stop_at": iso(o.stop_at),
    }


def order_view(o: MockOrder) -> Dict[str, Any]:
    # Math.round of JS: halves round up.
    fee = max(MIN_PRICE, (o.price * FEE_PERCENT + 50) // 100)
    rotations = [t for t in (o.rotated_by_token_at, o.rotated_by_order_at) if t is not None]
    return {
        "id": o.id,
        "proxy_id": o.proxy_id,
        "user_id": MOCK_USER_ID,
        "login": o.login,
        "password": o.password,
        "protocol": o.protocol,
        "host": o.host,
        "port": o.port,
        "ip_version": "IPv4",
        "private": o.type == "private",
        "geo_country": o.country,
        "geo_region": o.region,
        "geo_city": o.city,
        "geo_operator": o.operator,
        "rotate_ip_token": o.token,
        "rotate_ip_freq": o.rotate_ip_freq,
        "ip_rotated_at": iso(max(rotations)) if rotations else None,
        "city_rotation": o.city_rotation,
        "rotate_city_freq": o.rotate_city_freq,
        "city_rotated_at": None if o.rotated_city_at is None else iso(o.rotated_city_at),
        "credentials_changed_at": None,
        "credentials_change_seen_at": None,
        "fingerprint": o.fingerprint,
        "price": from_cents(o.price),
        "fee": from_cents(fee),
        "income": from_cents(o.price - fee),
        "bonus": None,
        "prolong_period": o.prolong_period,
        "prolong_status": None,
        "prolong_order_id": None,
        "period": o.period,
        "batch_order_id": o.batch_order_id,
        "stop_at": iso(o.stop_at),
        "created_at": iso(o.start_at),
        "updated_at": iso(o.updated_at),
    }


def buyer_order_view(o: MockOrder) -> Dict[str, Any]:
    return {
        **order_view(o),
        "proxy": {"id": o.proxy_id, "hostname": None},
        "cashback": None,
        "debit_bonus_transaction": None,
        "credit_bonus_transaction": None,
    }


# ----- client API -----


def balance(state: MockState, req: MockRequest, _: Tuple[int, ...]) -> Reply:
    return ok({"balance": from_cents(state.balance)})


def filters(state: MockState, req: MockRequest, _: Tuple[int, ...]) -> Reply:
    offers = in_stock(state, query_filter(req))
    countries = unique(o["country"] for o in offers)
    # The backend de-duplicates with array_unique and keeps the keys: reproduce the object form for > 2 countries.
    geo_country: Any = {str(i * 2): c for i, c in enumerate(countries)} if len(countries) > 2 else countries
    return ok(
        {
            "geo_country": geo_country,
            "geo_region": unique(region_of(o) for o in offers),
            "geo_city": unique(
                ({"geo_city": o["city"], "geo_country": o["country"]} for o in offers),
                lambda c: (c["geo_city"], c["geo_country"]),
            ),
            "geo_operator": unique(
                ({"geo_operator": o["operator"], "geo_country": o["country"]} for o in offers),
                lambda c: (c["geo_operator"], c["geo_country"]),
            ),
            "type": unique(o["type"] for o in offers),
            "protocol": unique(p for o in offers for p in o["protocol"]),
        }
    )


def tariffs(state: MockState, req: MockRequest, _: Tuple[int, ...]) -> Reply:
    offers = in_stock(state, query_filter(req))
    items = [(p, min_price(offers, p)) for p in PERIODS]
    return ok([{"period": p, "price": from_cents(c)} for p, c in items if c is not None])


def order(state: MockState, req: MockRequest, _: Tuple[int, ...]) -> Reply:
    body = body_of(req)
    errors: Errors = {}
    f = body_filter(body, errors)
    p = period(body.get("period"), errors)
    cents = price(body.get("price"), errors)
    if errors or p is None:
        return invalid(errors)
    offers = in_stock(state, f)
    lowest = min_price(offers, p)
    offer = next((o for o in offers if offer_price(o, p) == lowest), None)
    if offer is None or lowest != cents:
        return fail(400, "No proxies available to order")
    if state.balance < cents:
        return fail(400, "Low Balance")
    return ok(proxy_view(state.buy(offer, p, cents, pick_protocol(offer, f))), 201)


def proxies(state: MockState, req: MockRequest, _: Tuple[int, ...]) -> Reply:
    expired = qone(req, "expired")
    if expired is not None and expired not in ("0", "1"):
        return invalid({"expired": ["The selected expired is invalid."]})
    found = [o for o in state.orders.values() if (not state.active(o) if expired == "1" else state.active(o))]
    return ok([proxy_view(o) for o in found])


def update_freqs(o: MockOrder, body: Dict[str, Any], errors: Errors) -> None:
    ip_freq = body.get("rotate_ip_freq")
    if "rotate_ip_freq" in body:
        if isinstance(ip_freq, bool) or not isinstance(ip_freq, int):
            errors["rotate_ip_freq"] = ["The rotate ip freq field must be an integer."]
        elif ip_freq > 60:
            errors["rotate_ip_freq"] = ["The rotate ip freq must not be greater than 60."]
        elif ip_freq < 0:
            errors["rotate_ip_freq"] = ["The rotate ip freq must be at least 0."]
    if "rotate_city_freq" in body:
        city_freq = int_in(body["rotate_city_freq"], CITY_FREQS)
        if city_freq is None:
            errors["rotate_city_freq"] = ["The selected rotate city freq is invalid."]
        elif city_freq != 0 and not o.city_rotation:
            errors["rotate_city_freq"] = ["Proxy does not support server rotation within the city."]


def apply_freqs(state: MockState, o: MockOrder, body: Dict[str, Any]) -> None:
    if "rotate_ip_freq" in body:
        o.rotate_ip_freq = int(body["rotate_ip_freq"])
    if "rotate_city_freq" in body:
        o.rotate_city_freq = int(body["rotate_city_freq"])
    o.updated_at = state.now


def update_proxy(state: MockState, req: MockRequest, o: MockOrder) -> Reply:
    body = body_of(req)
    errors: Errors = {}
    update_freqs(o, body, errors)
    if errors:
        return invalid(errors)
    if not state.active(o):
        return fail(400, "Proxy expired.")
    apply_freqs(state, o, body)
    return ok(proxy_view(o))


def rotate_city(state: MockState, req: MockRequest, o: MockOrder) -> Reply:
    if not o.city_rotation:
        return fail(400, "Proxy does not support server rotation within the city.")
    if not state.active(o):
        return fail(400, "Order is not on sale")
    wait = cooldown(state, o.rotated_city_at, 180)
    if wait:
        return wait
    o.rotated_city_at = state.now
    return ok({"message": "Proxy server within the city will be changed soon."}, 202)


def fingerprint_profiles(state: MockState, req: MockRequest, o: MockOrder) -> Reply:
    if o.type != "private":
        return fail(400, "Provider doesn't support fingerprint.")
    return ok({"profiles": list(FINGERPRINTS), "current": o.fingerprint})


def set_fingerprint(state: MockState, req: MockRequest, o: MockOrder) -> Reply:
    body = body_of(req)
    if "fingerprint" not in body:
        return invalid({"fingerprint": ["The fingerprint field must be present."]})
    value = body["fingerprint"]
    if o.type != "private":
        if value is None:
            return fail(400, "Provider doesn't support fingerprint.")
        return invalid({"fingerprint": ["Provider doesn't support fingerprint."]})
    if value is not None and (not isinstance(value, str) or value not in FINGERPRINTS):
        return invalid({"fingerprint": ["Invalid fingerprint value."]})
    if not state.active(o):
        return fail(400, "Order is not on sale")
    o.fingerprint = value
    o.updated_at = state.now
    return Reply(204)


def rotate_by_token(state: MockState, req: MockRequest, _: Tuple[int, ...]) -> Reply:
    from_body = body_of(req).get("token")
    token = qone(req, "token") if from_body is None else from_body
    if token is None or token == "":
        return invalid({"token": ["The token field is required."]})
    if not isinstance(token, str):
        return invalid({"token": ["The token field must be a string."]})
    if len(token) != 64:
        return invalid({"token": ["The token field must be 64 characters."]})
    o = next((x for x in state.orders.values() if x.token == token), None)
    if o is None or not state.active(o):
        return fail(400, "Proxy expired or doesn't exist.")
    wait = cooldown(state, o.rotated_by_token_at, 120)
    if wait:
        return wait
    o.rotated_by_token_at = state.now
    return ok({"message": "Proxy IP-address will be rotated soon."}, 202)


# ----- sale -----


def catalog(state: MockState, req: MockRequest, _: Tuple[int, ...]) -> Reply:
    types = ("shared", "private")

    def price_of(country: str, type_: str, periods: Sequence[int]) -> Optional[str]:
        offers = [o for o in state.offers if o["country"] == country and o["type"] == type_ and o["stock"] > 0]
        prices = [c for c in (min_price(offers, p) for p in periods) if c is not None]
        return from_cents(min(prices)) if prices else None

    return ok(
        [
            {
                "country": country,
                "types": [{"type": t, "price": price_of(country, t, (1, 7, 30))} for t in types],
                "periods": [
                    {"period": p, "types": [{"type": t, "price": price_of(country, t, (p,))} for t in types]}
                    for p in (1, 7, 30)
                ],
            }
            for country in unique(o["country"] for o in state.offers)
        ]
    )


def countries(state: MockState, req: MockRequest, _: Tuple[int, ...]) -> Reply:
    return ok({"data": sorted(unique(o["country"] for o in state.offers))})


def pools(state: MockState, req: MockRequest, _: Tuple[int, ...]) -> Reply:
    errors: Errors = {}
    p = period(qone(req, "period"), errors, required=False)
    rotation = qone(req, "city_rotation")
    if rotation is not None and rotation not in BOOL_ANY:
        errors["city_rotation"] = ["The city rotation field must be true or false."]
    if errors:
        return invalid(errors)
    f = {**query_filter(req), "city_rotation": rotation is not None and rotation in BOOL_TRUE}
    items: List[Dict[str, Any]] = []
    for per in PERIODS if p is None else (p,):
        for o in in_stock(state, f):
            cents = offer_price(o, per)
            if cents is None:
                continue
            money = from_cents(cents)
            same = next(
                (
                    i
                    for i in items
                    if i["period"] == per
                    and i["filters"] == {"geo_country": o["country"], "type": o["type"]}
                    and i["price"] == money
                ),
                None,
            )
            if same is not None:
                same["count"] += o["stock"]
            else:
                filters_ = {"geo_country": o["country"], "type": o["type"]}
                items.append({"filters": filters_, "count": o["stock"], "price": money, "period": per})
    return ok({"data": items})


def pool(state: MockState, f: WireFilter, p: int, cents: int) -> Tuple[List[MockOffer], int]:
    """In-stock offers of the pool with exactly ``cents`` for ``p``, and their total stock."""
    offers = [o for o in in_stock(state, f) if offer_price(o, p) == cents]
    return offers, sum(o["stock"] for o in offers)


def count_of(raw: Any, allowed: range, errors: Errors) -> Optional[int]:
    count = None if raw is None else int_in(raw, allowed)
    if raw is None:
        errors["count"] = ["The count field is required."]
    elif count is None:
        errors["count"] = [f"The count field must be between {allowed.start} and {allowed.stop - 1}."]
    return count


def offer(state: MockState, req: MockRequest, _: Tuple[int, ...]) -> Reply:
    errors: Errors = {}
    type_ = qone(req, "filters[type]")
    if not type_:
        errors["filters.type"] = ["The filters.type field is required."]
    elif type_ not in ("private", "shared"):
        errors["filters.type"] = ["The selected filters.type is invalid."]
    p = period(qone(req, "period"), errors)
    cents = price(qone(req, "price"), errors)
    count = count_of(qone(req, "count"), range(1, 11), errors)
    if errors or p is None or count is None:
        return invalid(errors)

    rotation = qone(req, "filters[city_rotation]")
    f = {
        **query_filter(req, "filters"),
        "type": [type_],
        "city_rotation": rotation is not None and rotation in BOOL_TRUE,
    }
    offers, stock = pool(state, f, p, cents)
    if stock < count:
        return fail(400, "No proxies available to order")
    is_private = type_ == "private"
    return ok(
        {
            "geo_city": unique(o["city"] for o in offers),
            "geo_operator": unique(o["operator"] for o in offers),
            "rotate": {"configurable": True, "freq": None}
            if is_private
            else {"configurable": False, "freq": [5, 10, 15]},
            "network": ["4g"],
            "vpn": False,
            "fingerprint_supported": is_private,
        }
    )


def sale_body(req: MockRequest) -> Tuple[WireFilter, Optional[int], int, Errors]:
    """Body of ``sale/order`` and ``deferred-orders``: filters, period, price, showcase ids."""
    body = body_of(req)
    errors: Errors = {}
    f = body_filter(body, errors)
    p = period(body.get("period"), errors)
    cents = price(body.get("price"), errors)
    has_proxy = body.get("proxy_id") is not None
    has_shop = body.get("referrer_shop_id") is not None
    if has_proxy and not has_shop:
        errors["referrer_shop_id"] = ["The referrer shop id field is required when proxy id is present."]
    if has_shop and not has_proxy:
        errors["proxy_id"] = ["The proxy id field is required when referrer shop id is present."]
    # Showcases are not modelled: no proxy belongs to a seller.
    if has_proxy and has_shop:
        errors["proxy_id"] = ["The proxy_id is invalid."]
    return f, p, cents, errors


def sale_order(state: MockState, req: MockRequest, _: Tuple[int, ...]) -> Reply:
    f, p, cents, errors = sale_body(req)
    if errors or p is None:
        return invalid(errors)
    offers, _stock = pool(state, f, p, cents)
    if not offers or cents < MIN_PRICE:
        return fail(400, "No proxies available to order")
    if state.balance < cents:
        return fail(400, "Insufficient funds.")
    return ok({"data": order_view(state.buy(offers[0], p, cents, pick_protocol(offers[0], f)))}, 201)


def batch_order(state: MockState, req: MockRequest, _: Tuple[int, ...]) -> Reply:
    body = body_of(req)
    errors: Errors = {}
    f = body_filter(body, errors)
    p = period(body.get("period"), errors)
    cents = price(body.get("price"), errors)
    count = count_of(body.get("count"), range(2, 11), errors)
    if errors or p is None or count is None:
        return invalid(errors)

    offers, stock = pool(state, f, p, cents)
    if stock < count or cents < MIN_PRICE:
        return fail(400, "No proxies available to order")
    if state.balance < cents * count:
        return fail(400, "Insufficient funds.")
    # The real job runs in the background; the mock buys all `count` at once (all or nothing).
    id_ = state.next_id()
    for _i in range(count):
        o = next(x for x in offers if x["stock"] > 0)
        state.buy(o, p, cents, pick_protocol(o, f), id_)
    return ok(
        {
            "data": {
                "id": id_,
                "user_id": MOCK_USER_ID,
                "filters": sale_filters(f),
                "period": p,
                "price": from_cents(cents),
                "count": count,
                "status": "new",
                "created_at": iso(state.now),
                "updated_at": iso(state.now),
            }
        },
        201,
    )


def subscription_view(s: MockSubscription) -> Dict[str, Any]:
    return {
        "id": s.id,
        "user_id": MOCK_USER_ID,
        "email": s.email,
        "filters": s.filters,
        "period": s.period,
        "check_at": None,
        "satisfied_at": None,
        "created_at": iso(s.at),
        "updated_at": iso(s.at),
    }


def subscribe(state: MockState, req: MockRequest, _: Tuple[int, ...]) -> Reply:
    body = body_of(req)
    errors: Errors = {}
    f = body_filter(body, errors)
    p = period(body.get("period"), errors, required=False)
    email = body.get("email")
    if email is None or email == "":
        errors["email"] = ["The email field is required."]
    elif not isinstance(email, str) or not re.fullmatch(r"[^@\s]+@[^@\s]+", email):
        errors["email"] = ["The email field must be a valid email address."]
    if errors:
        return invalid(errors)

    stocked = any((bool(o["prices"]) if p is None else offer_price(o, p) is not None) for o in in_stock(state, f))
    if stocked:
        return fail(400, "Proxy in stock")
    stored = sale_filters(f)
    same = next(
        (s for s in state.subscriptions if s.email == email and s.period == p and s.filters == stored),
        None,
    )
    if same is not None:
        return ok({"data": subscription_view(same)})
    if len(state.subscriptions) >= MAX_SUBSCRIPTIONS:
        return fail(429, "The limit of 25 active subscriptions has been reached")
    sub = MockSubscription(state.next_id(), str(email), stored, p, state.now)
    state.subscriptions.append(sub)
    return ok({"data": subscription_view(sub)}, 201)


def deferred_view(d: MockDeferred) -> Dict[str, Any]:
    return {
        "id": d.id,
        "user_id": MOCK_USER_ID,
        "payment_order_id": None,
        "shop_user_id": None,
        "proxy_id": d.proxy_id,
        "filters": d.filters,
        "period": d.period,
        "price": from_cents(d.price),
        "test_allow_real": False,
        # Nothing links it to a top-up in the mock, so it stays `new`.
        "status": "new",
        "order_id": None,
        "created_at": iso(d.at),
        "updated_at": iso(d.at),
    }


def deferred_orders(state: MockState, req: MockRequest, _: Tuple[int, ...]) -> Reply:
    status = qone(req, "status")
    recent = qone(req, "recent")
    errors: Errors = {}
    statuses = ("new", "pending", "success", "missing", "low_balance", "failed", "expired")
    if status is not None and status not in statuses:
        errors["status"] = ["The selected status is invalid."]
    if recent is not None and recent not in ("0", "1"):
        errors["recent"] = ["The recent field must be true or false."]
    if errors:
        return invalid(errors)
    found = [d for d in state.deferred if status in (None, "new") and (recent != "1" or state.now - d.at <= 30 * 60)]
    return ok({"data": [deferred_view(d) for d in found]})


def create_deferred_order(state: MockState, req: MockRequest, _: Tuple[int, ...]) -> Reply:
    f, p, cents, errors = sale_body(req)
    if errors or p is None:
        return invalid(errors)
    if not pool(state, f, p, cents)[0]:
        return fail(400, "No proxies available to order")
    d = MockDeferred(state.next_id(), sale_filters(f), p, cents, None, state.now)
    state.deferred.append(d)
    return ok({"data": deferred_view(d)}, 201)


# ----- orders -----

_ZONE = re.compile(r"(?:[zZ]|[+-]\d{2}:?\d{2})$")


def parse_time(value: str) -> Optional[int]:
    """``from``/``to`` as seconds; a value without an offset is UTC+3, as on the backend."""
    text = value.replace(" ", "T")
    if not _ZONE.search(text):
        text = (text if "T" in text else f"{text}T00:00:00") + "+03:00"
    text = re.sub(r"[zZ]$", "+00:00", text)
    text = re.sub(r"([+-]\d{2})(\d{2})$", r"\1:\2", text)
    try:
        return int(datetime.fromisoformat(text).timestamp())
    except ValueError:
        return None


def list_orders(state: MockState, req: MockRequest, _: Tuple[int, ...]) -> Reply:
    errors: Errors = {}
    bounds: Dict[str, Optional[int]] = {"from": None, "to": None}
    for key in ("from", "to"):
        v = qone(req, key)
        if v is None:
            continue
        bounds[key] = parse_time(v)
        if bounds[key] is None:
            errors[key] = [f"The {key} field must be a valid date."]
    if errors:
        return invalid(errors)
    page_raw = qone(req, "page") or "1"
    page = max(1, int(page_raw) if re.fullmatch(r"\d+", page_raw) else 1)
    lo, hi = bounds["from"], bounds["to"]
    found = sorted(
        (o for o in state.orders.values() if (lo is None or o.start_at >= lo) and (hi is None or o.start_at <= hi)),
        key=lambda o: -o.id,
    )
    total = len(found)
    last_page = max(1, -(-total // PER_PAGE))
    data = [buyer_order_view(o) for o in found[(page - 1) * PER_PAGE : page * PER_PAGE]]
    path = f"{SITE}v1/orders/buyer"

    def url(n: int) -> str:
        return f"{path}?page={n}"

    prev_page = page - 1 if page > 1 else None
    next_page = page + 1 if page < last_page else None
    pages = [{"url": url(n), "label": str(n), "page": n, "active": n == page} for n in range(1, last_page + 1)]
    return ok(
        {
            "data": data,
            "links": {
                "first": url(1),
                "last": url(last_page),
                "prev": None if prev_page is None else url(prev_page),
                "next": None if next_page is None else url(next_page),
            },
            "meta": {
                "current_page": page,
                "from": (page - 1) * PER_PAGE + 1 if data else None,
                "last_page": last_page,
                "links": [
                    {
                        "url": None if prev_page is None else url(prev_page),
                        "label": "&laquo; Previous",
                        "page": prev_page,
                        "active": False,
                    },
                    *pages,
                    {
                        "url": None if next_page is None else url(next_page),
                        "label": "Next &raquo;",
                        "page": next_page,
                        "active": False,
                    },
                ],
                "path": path,
                "per_page": PER_PAGE,
                "to": (page - 1) * PER_PAGE + len(data) if data else None,
                "total": total,
            },
        }
    )


def update_order(state: MockState, req: MockRequest, o: MockOrder) -> Reply:
    body = body_of(req)
    errors: Errors = {}
    update_freqs(o, body, errors)
    prolong = body.get("prolong_period")
    if prolong is not None and int_in(prolong, o.periods) is None:
        errors["prolong_period"] = ["The selected renewal period is not available."]
    if errors:
        return invalid(errors)
    if not state.active(o):
        return fail(400, "Proxy expired.")
    apply_freqs(state, o, body)
    if "prolong_period" in body:
        o.prolong_period = None if prolong is None else int(prolong)
    return ok({"data": order_view(o)})


def rotate_order(state: MockState, req: MockRequest, o: MockOrder) -> Reply:
    if not state.active(o):
        return fail(400, "Order is not on sale")
    wait = cooldown(state, o.rotated_by_order_at, 60)
    if wait:
        return wait
    o.rotated_by_order_at = state.now
    return ok({"rotate_ip_available_in": 60}, 202)


def credentials(state: MockState, req: MockRequest, o: MockOrder) -> Reply:
    if not state.active(o):
        return fail(400, "Order is not on sale")
    return ok(
        {"data": {"protocol": o.protocol, "host": o.host, "port": o.port, "login": o.login, "password": o.password}}
    )


def external_ip(state: MockState, req: MockRequest, o: MockOrder) -> Reply:
    if not state.active(o):
        return fail(400, "Order is not on sale")
    return ok({"ip": f"192.0.2.{o.id % 256}"})


def vpn_config(state: MockState, req: MockRequest, o: MockOrder) -> Reply:
    if not state.active(o):
        return fail(400, "Order is not on sale")
    return Reply(
        200,
        text=f"client\ndev tun\nproto udp\nremote {o.host} 1194\nauth-user-pass\n",
        headers={
            "Content-Type": "text/plain; charset=UTF-8",
            "Content-Disposition": 'attachment; filename="config.ovpn"',
        },
    )


def change_protocol(state: MockState, req: MockRequest, o: MockOrder) -> Reply:
    to = body_of(req).get("protocol")
    if to is None:
        return invalid({"protocol": ["The protocol field is required."]})
    if to not in ("http", "socks5") or to == o.protocol:
        return invalid({"protocol": ["The selected protocol is invalid."]})
    if not state.active(o) or to not in o.protocols or o.protocol_changes >= 2:
        return fail(400, "Protocol change is not available.")
    changes = {"protocol": {"from": o.protocol, "to": to}, "port": {"from": o.port, "to": o.port + 10_000}}
    o.protocol = to
    o.port += 10_000
    o.protocol_changes += 1
    o.updated_at = state.now
    id_ = state.next_id()
    data = {"id": id_, "order_id": o.id, "changes": changes, "created_at": iso(state.now), "updated_at": iso(state.now)}
    return ok({"data": data}, 201)


def recovery_view(r: MockRecovery) -> Dict[str, Any]:
    return {
        "id": r.id,
        "order_id": r.order_id,
        "replace_allowed": r.replace_allowed,
        "state": "postcheck",
        "precheck": False,
        "reboot": "success",
        "postcheck": True,
        "replace": None,
        "replace_changes": None,
        # The mock recovers at once: the reboot helps.
        "status": "success",
        "ticket_id": None,
        "available_in": 0,
        "created_at": iso(r.at),
        "updated_at": iso(r.at),
    }


def recover(state: MockState, req: MockRequest, o: MockOrder) -> Reply:
    allowed = body_of(req).get("replace_allowed")
    if allowed is None:
        return invalid({"replace_allowed": ["The replace allowed field is required."]})
    if not isinstance(allowed, bool):
        return invalid({"replace_allowed": ["The replace allowed field must be true or false."]})
    if o.type != "private":
        return fail(400, "Recovery is not supported.")
    if not state.active(o):
        return fail(400, "Order is not on sale")
    r = MockRecovery(state.next_id(), o.id, allowed, state.now)
    state.recoveries[r.id] = r
    return ok({"data": recovery_view(r)}, 201)


def recovery(state: MockState, req: MockRequest, params: Tuple[int, ...]) -> Reply:
    r = state.recoveries.get(params[0])
    return ok({"data": recovery_view(r)}) if r else not_found("ProxyRecovery")


def feedback(state: MockState, req: MockRequest, o: MockOrder) -> Reply:
    body = body_of(req)
    errors: Errors = {}
    rating: Optional[bool] = None
    if "rating" in body:
        raw = body["rating"]
        if raw is True or raw == 1 or raw == "1":
            rating = True
        elif raw is False or raw == 0 or raw == "0":
            rating = False
        else:
            errors["rating"] = ["The rating field must be true or false."]
    review = body.get("review")
    if "review" in body and (not isinstance(review, str) or not 4 <= len(review) <= 255):
        errors["review"] = ["The review field must be between 4 and 255 characters."]
    if errors:
        return invalid(errors)
    existing = state.feedback.get(o.id)
    fb = existing or MockFeedback(state.next_id(), o.id, None, None, state.now, state.now)
    if rating is not None:
        fb.rating = rating
    if "review" in body:
        fb.review = review
    fb.updated_at = state.now
    state.feedback[o.id] = fb
    data = {
        "id": fb.id,
        "order_id": o.id,
        "rating": fb.rating,
        "review": fb.review,
        "created_at": iso(fb.created_at),
        "updated_at": iso(fb.updated_at),
    }
    return ok({"data": data}, 200 if existing else 201)


# ----- account -----


def payment(state: MockState, req: MockRequest, _: Tuple[int, ...]) -> Reply:
    spent = sum(o.price for o in state.orders.values())
    return ok(
        {
            "data": {
                "payment": {
                    "id": MOCK_USER_ID,
                    "id_user": MOCK_USER_ID,
                    "spent": _number(spent),
                    "income_usd": 0,
                    "income_now": 0,
                    "created_at": iso(state.now),
                    "updated_at": iso(state.now),
                    "balance": _number(state.balance),
                },
                "bonus": None,
            }
        }
    )


def _number(cents: int) -> float:
    """Cents as a JSON number of USD (``user/payment`` sends numbers)."""
    return cents / 100


def check_balance(state: MockState, req: MockRequest, _: Tuple[int, ...]) -> Reply:
    errors: Errors = {}
    cents = price(qone(req, "price"), errors)
    count = count_of(qone(req, "count"), range(1, 11), errors)
    if errors or count is None:
        return invalid(errors)
    total = cents * count
    enough = state.balance >= total
    usage = total if enough else max(state.balance, 0)
    return ok(
        {
            "data": {
                "enough": enough,
                "lack": from_cents(0 if enough else total - max(state.balance, 0)),
                "bonus_usage": "0.00",
                "bonus_left": "0.00",
                "bonus_credit": "0.00",
                "balance_usage": from_cents(usage),
                "balance_left": from_cents(state.balance - usage),
            }
        }
    )


def periods(state: MockState, req: MockRequest, _: Tuple[int, ...]) -> Reply:
    return ok({"data": list(PERIODS)})


def fee(state: MockState, req: MockRequest, _: Tuple[int, ...]) -> Reply:
    return ok({"data": {"percent": FEE_PERCENT, "min": from_cents(MIN_PRICE)}})


# ----- routing -----


def with_order(fn: Callable[[MockState, MockRequest, MockOrder], Reply]) -> Handler:
    """Wraps a handler of one order: 404 for an unknown id."""

    def handler(state: MockState, req: MockRequest, params: Tuple[int, ...]) -> Reply:
        o = state.orders.get(params[0])
        return fn(state, req, o) if o else not_found()

    return handler


def _route(methods: str, pattern: str, handler: Handler, public: bool = False) -> Route:
    return Route(tuple(methods.split()), re.compile(pattern), handler, public)


ROUTES: Sequence[Route] = (
    # Client API
    _route("GET", r"client/v1/balance", balance),
    _route("GET", r"client/v1/filters", filters),
    _route("GET", r"client/v1/tariffs", tariffs),
    _route("POST", r"client/v1/order", order),
    _route("GET", r"client/v1/proxies", proxies),
    _route("GET", r"client/v1/proxies/(\d+)", with_order(lambda s, r, o: ok(proxy_view(o)))),
    _route("PUT", r"client/v1/proxies/(\d+)", with_order(update_proxy)),
    _route("POST", r"client/v1/proxies/(\d+)/rotate-city", with_order(rotate_city)),
    _route("GET", r"client/v1/proxies/(\d+)/fingerprint-profiles", with_order(fingerprint_profiles)),
    _route("PUT", r"client/v1/proxies/(\d+)/fingerprint", with_order(set_fingerprint)),
    _route("GET POST PUT", r"client/v1/rotate", rotate_by_token, public=True),
    # api/v1: sale
    _route("GET", r"v1/sale/catalog", catalog, public=True),
    _route("GET", r"v1/sale/countries", countries, public=True),
    _route("GET", r"v1/sale/pools", pools),
    _route("GET", r"v1/sale/offer", offer),
    _route("POST", r"v1/sale/order", sale_order),
    _route("POST", r"v1/sale/batchOrder", batch_order),
    _route("POST", r"v1/sale/order/subscriptions", subscribe),
    _route("GET", r"v1/deferred-orders", deferred_orders),
    _route("POST", r"v1/deferred-orders", create_deferred_order),
    # api/v1: orders
    _route("GET", r"v1/orders/buyer", list_orders),
    _route("PUT", r"v1/orders/(\d+)", with_order(update_order)),
    _route("POST", r"v1/orders/(\d+)/rotate", with_order(rotate_order)),
    _route("GET", r"v1/orders/(\d+)/credentials", with_order(credentials)),
    _route("GET", r"v1/orders/(\d+)/external-ip", with_order(external_ip)),
    _route("GET", r"v1/orders/(\d+)/vpn-config", with_order(vpn_config)),
    _route("POST", r"v1/orders/(\d+)/protocol-change", with_order(change_protocol)),
    _route("POST", r"v1/orders/(\d+)/recover", with_order(recover)),
    _route("GET", r"v1/proxy-recoveries/(\d+)", recovery),
    _route("POST", r"v1/orders/(\d+)/feedback", with_order(feedback)),
    # api/v1: account
    _route("GET", r"v1/user/payment", payment),
    _route("GET", r"v1/user/payment/check-balance", check_balance),
    _route("GET", r"v1/config/periods", periods),
    _route("GET", r"v1/config/fee", fee),
)

_DEFAULT_MESSAGES: Mapping[int, str] = {
    400: "Bad Request",
    401: "Unauthenticated.",
    403: "This action is unauthorized.",
    404: "Order not found.",
    429: "Too Many Attempts.",
    456: "Banned",
    500: "Server Error",
}


def default_body(status: int) -> Any:
    """Default body of a status queued by ``fail_next`` without a body."""
    if status == 422:
        return {"message": "The given data was invalid.", "errors": {}}
    if 200 <= status < 300:
        return {}
    return {"message": _DEFAULT_MESSAGES.get(status, "Error")}
