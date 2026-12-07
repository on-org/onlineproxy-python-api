"""MockOnlineProxy through the real client: every operation, every control helper, errors and cooldowns."""

from __future__ import annotations

import json
from typing import Any, Tuple

import pytest

from onlineproxy import (
    ApiError,
    AuthError,
    BannedError,
    HttpRequest,
    MockOnlineProxy,
    NotFoundError,
    OnlineProxy,
    Proxy,
    RateLimitError,
    TransportError,
    ValidationError,
)


def with_proxy(**options: Any) -> Tuple[MockOnlineProxy, OnlineProxy, Proxy]:
    """A mock with one DE private proxy bought for a day."""
    mock = MockOnlineProxy(**options)
    client = mock.client()
    proxy = client.client.order(filters={"geo_country": ["DE"]}, period=1, price="2.50")
    return mock, client, proxy


def raw(mock: MockOnlineProxy, path: str, method: str = "GET", body: Any = None) -> Tuple[int, Any]:
    """A request straight to the mock transport with the mock's token: status and parsed body."""
    data = None if body is None else json.dumps(body).encode()
    request = HttpRequest(method, f"https://x.test/api/{path}", {"Authorization": "Bearer mock-key"}, data, 1)
    res = mock.transport(request)
    return res.status, json.loads(res.body) if res.body.startswith((b"{", b"[")) else res.body


def url_of(proxy: Proxy) -> str:
    assert proxy["rotate_ip_url"] is not None
    return proxy["rotate_ip_url"]


class TestAuthAndTransport:
    def test_missing_or_wrong_token_is_401(self) -> None:
        mock = MockOnlineProxy()
        for key in ("nope", ""):
            with pytest.raises(AuthError) as info:
                mock.client(api_key=key).client.balance()
            assert (info.value.status, info.value.message) == (401, "Unauthenticated.")

    def test_rotate_catalog_countries_need_no_token(self) -> None:
        anon = MockOnlineProxy().client(api_key="")
        assert len(anon.sale.catalog()) == 2
        assert anon.sale.countries() == ["DE", "US"]
        with pytest.raises(ApiError) as info:
            anon.client.rotate("t" * 64)
        assert info.value.status == 400
        with pytest.raises(AuthError):
            anon.sale.pools()

    def test_transport_of_a_hand_built_client_any_base_url_logs_requests(self) -> None:
        mock = MockOnlineProxy(api_key="k", balance="5.00")
        client = OnlineProxy("k", lang="de", transport=mock.transport)
        assert client.client.balance() == {"balance": "5.00"}
        client.client.tariffs({"geo_country": ["DE"]})
        first, second = mock.requests
        assert (first.method, first.path, first.query, first.body) == ("GET", "client/v1/balance", {"lang": "de"}, None)
        assert first.headers["authorization"] == "Bearer k"
        assert first.headers["accept"] == "application/json"
        assert (second.path, second.query) == ("client/v1/tariffs", {"geo_country[]": ["DE"], "lang": "de"})

    def test_unknown_route_non_json_404(self) -> None:
        mock = MockOnlineProxy()
        assert mock.transport(HttpRequest("GET", "https://x.test/api/nope", {}, None, 1)).status == 404
        assert raw(mock, "client/v1/balance", "POST")[0] == 405
        with pytest.raises(NotFoundError):
            mock.client().orders.recovery(1)


class TestClientApi:
    def test_filters_normalized_object_form_above_two_countries(self) -> None:
        mock = MockOnlineProxy()
        client = mock.client()
        assert client.client.filters() == {
            "geo_country": ["DE", "US"],
            "geo_region": ["Land Berlin", "New York"],
            "geo_city": [
                {"geo_city": "Berlin", "geo_country": "DE"},
                {"geo_city": "New York", "geo_country": "US"},
            ],
            "geo_operator": [
                {"geo_operator": "Vodafone", "geo_country": "DE"},
                {"geo_operator": "Verizon", "geo_country": "US"},
            ],
            "type": ["private", "shared"],
            "protocol": ["http", "socks5"],
        }
        mock.add_offer(
            {
                "country": "GB",
                "type": "shared",
                "operator": "EE",
                "city": "London",
                "protocol": ["http"],
                "prices": {1: "1.00"},
                "stock": 1,
            }
        )
        assert raw(mock, "client/v1/filters")[1]["geo_country"] == {"0": "DE", "2": "US", "4": "GB"}
        assert client.client.filters()["geo_country"] == ["DE", "US", "GB"]
        assert client.client.filters({"type": ["shared"], "protocol": ["socks5"]})["geo_country"] == ["US"]
        mock.set_stock("US", "shared", 0)
        assert client.client.filters({"type": ["shared"]})["geo_country"] == ["GB"]

    def test_tariffs_minimum_price_per_period(self) -> None:
        client = MockOnlineProxy().client()
        assert client.client.tariffs() == [
            {"period": 1, "price": "0.90"},
            {"period": 7, "price": "5.00"},
            {"period": 30, "price": "18.00"},
        ]
        assert client.client.tariffs({"geo_country": ["DE"]}) == [
            {"period": 1, "price": "2.50"},
            {"period": 7, "price": "12.00"},
            {"period": 30, "price": "40.00"},
        ]
        assert client.client.tariffs({"geo_country": ["FR"]}) == []

    def test_order_201_stock_and_balance_down_deterministic_token(self) -> None:
        mock, client, proxy = with_proxy()
        assert proxy == {
            "id": 1,
            "login": "user1",
            "password": "pass1",
            "protocol": "http",
            "host": "proxy1.mock.invalid",
            "port": 10001,
            "geo_country": "DE",
            "geo_city": "Berlin",
            "geo_operator": "Vodafone",
            "private": True,
            "rotate_ip_url": "https://onlineproxy.io/api/client/v1/rotate?token=t" + "1".rjust(63, "0"),
            "rotate_ip_freq": 0,
            "rotate_ip_freq_options": None,
            "city_rotation": True,
            "rotate_city_freq": 0,
            "start_at": "2026-01-01T00:00:00.000000Z",
            "stop_at": "2026-01-02T00:00:00.000000Z",
        }
        assert mock.balance() == "97.50"
        assert client.client.balance() == {"balance": "97.50"}
        assert len(mock.orders()) == 1
        socks = client.client.order(filters={"geo_country": ["US"], "protocol": ["socks5"]}, period=7, price="5.00")
        assert (socks["protocol"], socks["private"], socks["city_rotation"]) == ("socks5", False, False)

    def test_order_422_and_400(self) -> None:
        mock = MockOnlineProxy(balance="1.00")
        client = mock.client()
        with pytest.raises(ValidationError) as invalid:
            client.client.order(period=0, price="1")
        assert invalid.value.errors == {"period": ["The selected period is invalid."]}
        status, body = raw(mock, "client/v1/order", "POST", {})
        assert status == 422
        assert body["message"] == "The period field is required. (and 1 more error)"
        assert set(body["errors"]) == {"period", "price"}
        with pytest.raises(ApiError, match=r"No proxies available to order") as info:
            client.client.order(filters={"geo_country": ["DE"]}, period=1, price="2.40")
        assert info.value.status == 400
        with pytest.raises(ApiError, match=r"Low Balance"):
            client.client.order(filters={"geo_country": ["DE"]}, period=1, price="2.50")
        mock.set_balance("100.00")
        mock.set_stock("DE", "private", 0)
        with pytest.raises(ApiError) as info:
            client.client.order(filters={"geo_country": ["DE"]}, period=1, price="2.50")
        assert info.value.status == 400

    def test_proxies_proxy_expire_advance_clock(self) -> None:
        mock, client, proxy = with_proxy()
        assert [p["id"] for p in client.client.proxies()] == [proxy["id"]]
        assert client.client.proxies(expired=True) == []
        mock.advance_clock(86_400)
        assert client.client.proxies() == []
        assert [p["id"] for p in client.client.proxies(expired=True)] == [proxy["id"]]
        assert client.client.proxy(proxy["id"])["id"] == proxy["id"]
        with pytest.raises(NotFoundError, match=r"Order not found\."):
            client.client.proxy(99)

        second = client.client.order(filters={"geo_country": ["DE"]}, period=1, price="2.50")
        mock.expire(second["id"])
        assert client.client.proxies() == []
        with pytest.raises(ValueError):
            mock.expire(99)

    def test_update_proxy(self) -> None:
        mock, client, proxy = with_proxy()
        updated = client.client.update_proxy(proxy["id"], rotate_ip_freq=5, rotate_city_freq=2)
        assert (updated["rotate_ip_freq"], updated["rotate_city_freq"]) == (5, 2)
        with pytest.raises(ValidationError) as info:
            client.client.update_proxy(proxy["id"], rotate_ip_freq=61)
        assert info.value.errors == {"rotate_ip_freq": ["The rotate ip freq must not be greater than 60."]}
        shared = client.client.order(filters={"geo_country": ["US"]}, period=1, price="0.90")
        with pytest.raises(ValidationError):
            client.client.update_proxy(shared["id"], rotate_city_freq=8)
        mock.expire(proxy["id"])
        with pytest.raises(ApiError, match=r"Proxy expired\.") as err:
            client.client.update_proxy(proxy["id"], rotate_ip_freq=0)
        assert err.value.status == 400

    def test_rotate_city_cooldown_180(self) -> None:
        mock, client, proxy = with_proxy()
        assert client.client.rotate_city(proxy["id"]) is True
        mock.advance_clock(30)
        with pytest.raises(RateLimitError) as info:
            client.client.rotate_city(proxy["id"])
        assert (info.value.retry_after, info.value.message) == (150, "Too many attempts. Try again in 150 seconds.")
        mock.advance_clock(150)
        assert client.client.rotate_city(proxy["id"]) is True
        shared = client.client.order(filters={"geo_country": ["US"]}, period=1, price="0.90")
        with pytest.raises(ApiError) as err:
            client.client.rotate_city(shared["id"])
        assert err.value.status == 400

    def test_fingerprint(self) -> None:
        _, client, proxy = with_proxy()
        profiles = client.client.fingerprint_profiles(proxy["id"])
        assert profiles["current"] is None
        assert "Linux" in profiles["profiles"]
        assert client.client.set_fingerprint(proxy["id"], "Linux") is True
        assert client.client.fingerprint_profiles(proxy["id"])["current"] == "Linux"
        with pytest.raises(ValidationError) as info:
            client.client.set_fingerprint(proxy["id"], "BeOS")
        assert info.value.errors == {"fingerprint": ["Invalid fingerprint value."]}
        assert client.client.set_fingerprint(proxy["id"], None) is True
        assert client.client.fingerprint_profiles(proxy["id"])["current"] is None
        shared = client.client.order(filters={"geo_country": ["US"]}, period=1, price="0.90")
        with pytest.raises(ApiError, match=r"Provider doesn't support fingerprint\.") as err:
            client.client.fingerprint_profiles(shared["id"])
        assert err.value.status == 400
        with pytest.raises(ApiError) as err:
            client.client.set_fingerprint(shared["id"], None)
        assert err.value.status == 400
        with pytest.raises(ValidationError):
            client.client.set_fingerprint(shared["id"], "Linux")

    def test_rotate_by_token(self) -> None:
        mock, client, proxy = with_proxy()
        assert client.client.rotate(url_of(proxy)) is True
        assert "authorization" not in mock.requests[-1].headers
        mock.advance_clock(119)
        with pytest.raises(RateLimitError) as info:
            client.client.rotate(url_of(proxy))
        assert (info.value.retry_after, info.value.message) == (1, "Too many attempts. Try again in 1 seconds.")
        mock.advance_clock(1)
        assert client.client.rotate(url_of(proxy)) is True
        with pytest.raises(ApiError, match=r"Proxy expired or doesn't exist\.") as err:
            client.client.rotate("u" * 64)
        assert err.value.status == 400
        with pytest.raises(ValidationError) as missing:
            client.client.rotate("")
        assert missing.value.errors == {"token": ["The token field is required."]}
        mock.expire(proxy["id"])
        mock.advance_clock(200)
        with pytest.raises(ApiError) as err:
            client.client.rotate(url_of(proxy))
        assert err.value.status == 400


class TestSale:
    def test_catalog(self) -> None:
        de, us = MockOnlineProxy().client().sale.catalog()
        none_shared = {"type": "shared", "price": None}
        assert de == {
            "country": "DE",
            "types": [none_shared, {"type": "private", "price": "2.50"}],
            "periods": [
                {"period": 1, "types": [none_shared, {"type": "private", "price": "2.50"}]},
                {"period": 7, "types": [none_shared, {"type": "private", "price": "12.00"}]},
                {"period": 30, "types": [none_shared, {"type": "private", "price": "40.00"}]},
            ],
        }
        assert us["types"] == [{"type": "shared", "price": "0.90"}, {"type": "private", "price": None}]

    def test_pools(self) -> None:
        client = MockOnlineProxy().client()
        assert client.sale.pools({"geo_country": ["DE"]}, period=7) == [
            {"filters": {"geo_country": "DE", "type": "private"}, "count": 5, "price": "12.00", "period": 7}
        ]
        assert len(client.sale.pools()) == 6
        assert len(client.sale.pools(city_rotation=True)) == 3

    def test_offer(self) -> None:
        client = MockOnlineProxy().client()
        assert client.sale.offer(filters={"type": "private"}, period=1, price="2.50", count=5) == {
            "geo_city": ["Berlin"],
            "geo_operator": ["Vodafone"],
            "rotate": {"configurable": True, "freq": None},
            "network": ["4g"],
            "vpn": False,
            "fingerprint_supported": True,
        }
        with pytest.raises(ApiError) as err:
            client.sale.offer(filters={"type": "private"}, period=1, price="2.50", count=6)
        assert err.value.status == 400
        with pytest.raises(ValidationError) as verr:
            client.sale.offer(filters={"type": "private"}, period=1, price="2.50", count=11)
        assert "count" in verr.value.errors

    def test_order_many(self) -> None:
        mock = MockOnlineProxy(balance="3.00")
        client = mock.client()
        order = client.sale.order_many(filters={"geo_country": ["DE"]}, period=1, price="2.50")
        expected = {
            "id": 1,
            "price": "2.50",
            "fee": "0.75",
            "income": "1.75",
            "ip_version": "IPv4",
            "geo_region": "Land Berlin",
            "batch_order_id": None,
        }
        assert {k: order[k] for k in expected} == expected  # type: ignore[literal-required]
        assert mock.balance() == "0.50"
        with pytest.raises(ApiError, match=r"No proxies available to order"):
            client.sale.order_many(period=1, price="2.49")
        with pytest.raises(ApiError, match=r"Insufficient funds\."):
            client.sale.order_many(period=1, price="2.50")
        with pytest.raises(ValidationError) as verr:
            client.sale.order_many(period=1, price="2.50", proxy_id=1, referrer_shop_id="x")
        assert verr.value.errors == {"proxy_id": ["The proxy_id is invalid."]}

    def test_batch_order_all_or_nothing(self) -> None:
        mock = MockOnlineProxy()
        client = mock.client()
        batch = client.sale.batch_order(filters={"geo_country": ["US"]}, period=1, price="0.90", count=3)
        assert (batch["id"], batch["count"], batch["status"], batch["price"]) == (1, 3, "new", "0.90")
        assert batch["filters"]["geo_country"] == ["US"]
        assert batch["filters"]["type"] == []
        assert batch["filters"]["city_rotation"] is False
        assert [o.batch_order_id for o in mock.orders()] == [1, 1, 1]
        assert mock.balance() == "97.30"
        with pytest.raises(ApiError) as err:
            client.sale.batch_order(period=1, price="0.90", count=3)
        assert err.value.status == 400
        assert len(mock.orders()) == 3
        assert [o["batch_order_id"] for o in client.orders.list()["data"]] == [1, 1, 1]

    def test_subscribe(self) -> None:
        mock = MockOnlineProxy()
        client = mock.client()
        with pytest.raises(ApiError, match=r"Proxy in stock") as err:
            client.sale.subscribe(filters={"geo_country": ["DE"]}, email="me@example.com")
        assert err.value.status == 400
        mock.set_stock("DE", "private", 0)
        sub = client.sale.subscribe(filters={"geo_country": ["DE"]}, period=7, email="me@example.com")
        assert (sub["email"], sub["period"], sub["satisfied_at"]) == ("me@example.com", 7, None)
        assert sub["filters"]["geo_country"] == ["DE"]
        assert client.sale.subscribe(filters={"geo_country": ["DE"]}, period=7, email="me@example.com") == sub
        for i in range(1, 25):
            client.sale.subscribe(filters={"geo_country": ["DE"]}, email=f"u{i}@example.com")
        with pytest.raises(RateLimitError) as info:
            client.sale.subscribe(filters={"geo_country": ["DE"]}, email="last@example.com")
        assert info.value.retry_after is None
        with pytest.raises(ValidationError):
            client.sale.subscribe(email="not-an-email")

    def test_deferred_orders(self) -> None:
        mock = MockOnlineProxy(balance="0.00")
        client = mock.client()
        deferred = client.sale.create_deferred_order(filters={"geo_country": ["DE"]}, period=1, price="2.50")
        assert (deferred["status"], deferred["price"], deferred["order_id"]) == ("new", "2.50", None)
        assert deferred["filters"]["geo_country"] == ["DE"]
        assert mock.balance() == "0.00"
        assert client.sale.deferred_orders() == [deferred]
        assert client.sale.deferred_orders(status="success") == []
        mock.advance_clock(31 * 60)
        assert client.sale.deferred_orders(recent=True) == []
        with pytest.raises(ApiError) as err:
            client.sale.create_deferred_order(period=1, price="9.99")
        assert err.value.status == 400


class TestOrders:
    def test_list_pagination_and_from_to(self) -> None:
        offer = {
            "country": "DE",
            "type": "private",
            "operator": "O2",
            "city": "Munich",
            "protocol": ["http"],
            "prices": {1: "1.00"},
            "stock": 20,
        }
        mock = MockOnlineProxy(balance="1000.00", offers=[offer])  # type: ignore[list-item]
        client = mock.client()
        for _ in range(16):
            client.client.order(period=1, price="1.00")
            mock.advance_clock(60)
        first = client.orders.list()
        assert len(first["data"]) == 15
        assert first["data"][0]["id"] == 16
        meta = first["meta"]
        assert (meta["current_page"], meta["last_page"], meta["from"], meta["to"]) == (1, 2, 1, 15)
        assert (meta["total"], meta["per_page"]) == (16, 15)
        assert first["links"]["next"] == "https://onlineproxy.io/api/v1/orders/buyer?page=2"
        assert [o["id"] for o in client.orders.list(page=2)["data"]] == [1]
        empty = client.orders.list(page=3)["meta"]
        assert (empty["from"], empty["to"]) == (None, None)
        window = client.orders.list(from_="2026-01-01T00:01:00Z", to="2026-01-01T00:02:00Z")
        assert [o["id"] for o in window["data"]] == [3, 2]
        assert len(client.orders.list(from_="2026-01-01 03:01:00")["data"]) == 15  # no offset = UTC+3

    def test_update(self) -> None:
        mock, client, proxy = with_proxy()
        order = client.orders.update(proxy["id"], rotate_ip_freq=10, prolong_period=7)
        assert (order["rotate_ip_freq"], order["prolong_period"]) == (10, 7)
        assert client.orders.update(proxy["id"], prolong_period=None)["prolong_period"] is None
        with pytest.raises(ValidationError) as verr:
            client.orders.update(proxy["id"], prolong_period=14)
        assert verr.value.errors == {"prolong_period": ["The selected renewal period is not available."]}
        mock.expire(proxy["id"])
        with pytest.raises(ApiError, match=r"Proxy expired\.") as err:
            client.orders.update(proxy["id"])
        assert err.value.status == 400

    def test_rotate_cooldown_60_sets_ip_rotated_at(self) -> None:
        mock, client, proxy = with_proxy()
        assert client.orders.rotate(proxy["id"]) == {"rotate_ip_available_in": 60}
        mock.advance_clock(59)
        with pytest.raises(RateLimitError) as info:
            client.orders.rotate(proxy["id"])
        assert info.value.retry_after == 1
        mock.advance_clock(1)
        assert client.orders.rotate(proxy["id"]) == {"rotate_ip_available_in": 60}
        assert client.orders.list()["data"][0]["ip_rotated_at"] == "2026-01-01T00:01:00.000000Z"

    def test_credentials_external_ip_vpn_config_400_once_expired(self) -> None:
        mock, client, proxy = with_proxy()
        assert client.orders.credentials(proxy["id"]) == {
            "protocol": "http",
            "host": "proxy1.mock.invalid",
            "port": 10001,
            "login": "user1",
            "password": "pass1",
        }
        assert client.orders.external_ip(proxy["id"]) == {"ip": "192.0.2.1"}
        vpn = client.orders.vpn_config(proxy["id"])
        assert (vpn["content_type"], vpn["filename"]) == ("text/plain", "config.ovpn")
        assert b"remote proxy1.mock.invalid" in vpn["bytes"]
        mock.expire(proxy["id"])
        for call in (client.orders.credentials, client.orders.external_ip, client.orders.vpn_config):
            with pytest.raises(ApiError, match=r"Order is not on sale") as err:
                call(proxy["id"])
            assert err.value.status == 400
        with pytest.raises(NotFoundError):
            client.orders.vpn_config(99)

    def test_change_protocol_at_most_twice(self) -> None:
        _, client, proxy = with_proxy()
        change = client.orders.change_protocol(proxy["id"], "socks5")
        assert change["order_id"] == proxy["id"]
        assert change["changes"] == {
            "protocol": {"from": "http", "to": "socks5"},
            "port": {"from": 10001, "to": 20001},
        }
        creds = client.orders.credentials(proxy["id"])
        assert (creds["protocol"], creds["port"]) == ("socks5", 20001)
        with pytest.raises(ValidationError):
            client.orders.change_protocol(proxy["id"], "socks5")
        client.orders.change_protocol(proxy["id"], "http")
        with pytest.raises(ApiError, match=r"Protocol change is not available\.") as err:
            client.orders.change_protocol(proxy["id"], "socks5")
        assert err.value.status == 400

    def test_recover_and_recovery(self) -> None:
        _, client, proxy = with_proxy()
        recovery = client.orders.recover(proxy["id"], replace_allowed=True)
        assert (recovery["order_id"], recovery["replace_allowed"]) == (proxy["id"], True)
        assert (recovery["status"], recovery["available_in"]) == ("success", 0)
        assert client.orders.recovery(recovery["id"]) == recovery
        with pytest.raises(NotFoundError, match=r"ProxyRecovery not found\."):
            client.orders.recovery(999)
        shared = client.client.order(filters={"geo_country": ["US"]}, period=1, price="0.90")
        with pytest.raises(ApiError, match=r"Recovery is not supported\.") as err:
            client.orders.recover(shared["id"], replace_allowed=False)
        assert err.value.status == 400

    def test_feedback_201_then_200_update(self) -> None:
        mock, client, proxy = with_proxy()
        created = client.orders.feedback(proxy["id"], rating=True)
        assert (created["order_id"], created["rating"], created["review"]) == (proxy["id"], True, None)
        updated = client.orders.feedback(proxy["id"], review="Works fine")
        assert (updated["id"], updated["rating"], updated["review"]) == (created["id"], True, "Works fine")
        assert raw(mock, f"v1/orders/{proxy['id']}/feedback", "POST", {"rating": False})[0] == 200
        with pytest.raises(ValidationError):
            client.orders.feedback(proxy["id"], review="no")


class TestAccount:
    def test_payment_check_balance_periods_fee(self) -> None:
        _, client, _ = with_proxy()
        balances = client.account.payment()
        payment = balances["payment"]
        assert payment is not None
        assert (payment["balance"], payment["spent"], balances["bonus"]) == (97.5, 2.5, None)
        assert client.account.check_balance("40.00", 3) == {
            "enough": False,
            "lack": "22.50",
            "bonus_usage": "0.00",
            "bonus_left": "0.00",
            "bonus_credit": "0.00",
            "balance_usage": "97.50",
            "balance_left": "0.00",
        }
        check = client.account.check_balance("1.00", 2)
        assert (check["enough"], check["balance_usage"], check["balance_left"]) == (True, "2.00", "95.50")
        with pytest.raises(ValidationError):
            client.account.check_balance("1.00", 11)
        assert client.account.periods() == [1, 7, 14, 30]
        assert client.account.fee() == {"percent": 30, "min": "0.30"}


class TestControlApi:
    def test_fail_next(self) -> None:
        mock = MockOnlineProxy()
        client = mock.client()
        mock.fail_next(401)
        with pytest.raises(AuthError, match=r"Unauthenticated\."):
            client.client.balance()
        mock.fail_next(404)
        with pytest.raises(NotFoundError):
            client.client.balance()
        mock.fail_next(422, {"message": "Bad.", "errors": {"period": ["Bad."]}})
        with pytest.raises(ValidationError) as verr:
            client.client.balance()
        assert verr.value.errors == {"period": ["Bad."]}
        mock.fail_next(429)
        with pytest.raises(RateLimitError) as info:
            client.client.balance()
        assert (info.value.retry_after, info.value.message) == (60, "Too Many Attempts.")
        mock.fail_next(456)
        with pytest.raises(BannedError):
            client.client.balance()
        mock.fail_next(400, {"message": "Nope"})
        with pytest.raises(ApiError, match=r"Nope") as err:
            client.client.balance()
        assert err.value.status == 400

        mock.fail_next(200, {"error": "WARNING_LOW_BALANCE"}, path="v1/sale/order")
        assert client.client.balance() == {"balance": "100.00"}
        with pytest.raises(ApiError) as err:
            client.sale.order_many(period=1, price="2.50")
        assert type(err.value) is ApiError
        assert (err.value.status, err.value.message) == (200, "WARNING_LOW_BALANCE")
        assert mock.orders() == []

    def test_fail_next_transport_once(self) -> None:
        mock = MockOnlineProxy()
        client = mock.client()
        mock.fail_next_transport()
        with pytest.raises(TransportError) as info:
            client.client.balance()
        assert info.value.status == 502
        mock.fail_next_transport(status=503, path="v1/config/fee")
        client.client.balance()
        with pytest.raises(TransportError) as info:
            client.account.fee()
        assert info.value.status == 503
        client.account.fee()

    def test_set_balance_add_offer_set_stock_options_validated(self) -> None:
        mock = MockOnlineProxy()
        mock.set_balance("0.50")
        assert mock.balance() == "0.50"
        with pytest.raises(TypeError):
            mock.set_balance("1.234")
        with pytest.raises(ValueError):
            mock.set_stock("FR", "private", 1)
        with pytest.raises(ValueError):
            mock.advance_clock(-1)
        with pytest.raises(TypeError):
            MockOnlineProxy(balance="x")
        with pytest.raises(TypeError):
            MockOnlineProxy(clock="nope")
        mock.add_offer(
            {
                "country": "FR",
                "type": "shared",
                "operator": "Orange",
                "city": "Paris",
                "protocol": ["http"],
                "prices": {14: "0.40"},
                "stock": 1,
            }
        )
        assert mock.client().client.tariffs({"geo_country": ["FR"]}) == [{"period": 14, "price": "0.40"}]

    def test_clock_option_and_reset(self) -> None:
        mock = MockOnlineProxy(clock="2030-05-01T12:00:00Z")
        client = mock.client()
        proxy = client.client.order(filters={"geo_country": ["DE"]}, period=7, price="12.00")
        assert (proxy["start_at"], proxy["stop_at"]) == ("2030-05-01T12:00:00.000000Z", "2030-05-08T12:00:00.000000Z")
        mock.advance_clock(100)
        mock.fail_next(500)
        mock.reset()
        assert mock.orders() == []
        assert mock.requests == []
        assert mock.balance() == "100.00"
        assert client.client.balance() == {"balance": "100.00"}
        again = client.client.order(filters={"geo_country": ["DE"]}, period=7, price="12.00")
        assert (again["id"], again["start_at"]) == (1, "2030-05-01T12:00:00.000000Z")

    def test_orders_returns_copies(self) -> None:
        mock, _, proxy = with_proxy()
        copy = mock.orders()[0]
        copy.stop_at = 0
        assert mock.orders()[0].stop_at > 0
        assert copy.id == proxy["id"]
