"""``client.client`` (Client API) through a fake transport with the captures as answers."""

from __future__ import annotations

import pytest

from onlineproxy import NotFoundError, ValidationError

from .helpers import Reply, fake_client, fixture

PROXY = fixture("get_api_client_v1_proxies_order_flow_200")


def test_balance_get_money_stays_a_string() -> None:
    client, fake = fake_client(Reply(fixture("get_api_client_v1_balance_200")))
    assert client.client.balance() == {"balance": "97.50"}
    assert (fake.last().method, fake.last().path) == ("GET", "client/v1/balance")


def test_filters_object_lists_become_lists_in_order() -> None:
    client, fake = fake_client(Reply(fixture("get_api_client_v1_filters_200")))
    filters = client.client.filters({"geo_country": ["US", "DE"], "type": ["private"]})
    assert fake.last().path == "client/v1/filters"
    assert fake.last().query == [("geo_country[]", "US"), ("geo_country[]", "DE"), ("type[]", "private")]
    assert filters == {
        "geo_country": ["US", "DE", "GB"],
        "geo_region": ["New York", "Land Berlin", "England"],
        "geo_city": [
            {"geo_city": "New York", "geo_country": "US"},
            {"geo_city": "Berlin", "geo_country": "DE"},
            {"geo_city": "London", "geo_country": "GB"},
        ],
        "geo_operator": [
            {"geo_operator": "Verizon", "geo_country": "US"},
            {"geo_operator": "Telekom", "geo_country": "DE"},
            {"geo_operator": "EE", "geo_country": "GB"},
        ],
        "type": ["private", "shared"],
        "protocol": ["http", "socks5"],
    }


def test_filters_plain_lists_and_none_items_stay() -> None:
    body = {"geo_country": ["RU", None], "geo_region": [], "geo_city": [], "geo_operator": [], "type": ["shared"]}
    client, fake = fake_client(Reply({**body, "protocol": ["http"]}))
    assert client.client.filters() == {**body, "protocol": ["http"]}
    assert fake.last().query == []


def test_tariffs_with_filters() -> None:
    client, fake = fake_client(Reply(fixture("get_api_client_v1_tariffs_200")))
    tariffs = client.client.tariffs({"geo_country": ["UA"], "protocol": ["http", "socks5"]})
    assert tariffs[1] == {"period": 7, "price": "3.25"}
    assert fake.last().query == [("geo_country[]", "UA"), ("protocol[]", "http"), ("protocol[]", "socks5")]


def test_order_post_json_body_empty_filters_omitted() -> None:
    client, fake = fake_client(Reply(PROXY, 201), Reply(PROXY, 201))
    proxy = client.client.order(
        filters={"geo_country": ["DE"], "geo_city": [], "type": ["private"], "city_rotation": False},
        period=1,
        price="2.50",
    )
    assert proxy == PROXY
    call = fake.calls[0]
    assert (call.method, call.path) == ("POST", "client/v1/order")
    assert call.headers["Content-Type"] == "application/json"
    assert call.body == {
        "filters": {"geo_country": ["DE"], "type": ["private"], "city_rotation": False},
        "period": 1,
        "price": "2.50",
    }
    client.client.order(period=7, price="12.00")
    assert fake.calls[1].body == {"period": 7, "price": "12.00"}


def test_proxies_expired_as_1_0_omitted_when_unset() -> None:
    client, fake = fake_client(
        Reply(fixture("get_api_client_v1_proxies_flow_200")),
        Reply(fixture("get_api_client_v1_proxies_200")),
        Reply([]),
    )
    first = client.client.proxies()[0]
    assert (first["id"], first["rotate_ip_freq_options"], first["private"]) == (3122, None, True)
    assert client.client.proxies(expired=True) == []
    client.client.proxies(expired=False)
    assert [c.query for c in fake.calls] == [[], [("expired", "1")], [("expired", "0")]]


def test_proxy_get_by_id_404_not_found() -> None:
    client, fake = fake_client(Reply(PROXY), Reply(fixture("get_api_client_v1_proxies_order_404"), 404))
    assert client.client.proxy(3122) == PROXY
    assert fake.calls[0].path == "client/v1/proxies/3122"
    with pytest.raises(NotFoundError, match=r"Order not found\."):
        client.client.proxy(1)


def test_update_proxy_put_422_carries_errors() -> None:
    client, fake = fake_client(
        Reply(fixture("put_api_client_v1_proxies_order_flow_200")),
        Reply(fixture("put_api_client_v1_proxies_order_flow_422"), 422),
    )
    assert client.client.update_proxy(3122, rotate_ip_freq=0, rotate_city_freq=2)["id"] == 3122
    assert fake.calls[0].method == "PUT"
    assert fake.calls[0].body == {"rotate_ip_freq": 0, "rotate_city_freq": 2}
    with pytest.raises(ValidationError) as info:
        client.client.update_proxy(3122, rotate_ip_freq=61)
    assert info.value.errors == {"rotate_ip_freq": ["The rotate ip freq must not be greater than 60."]}
    assert fake.calls[1].body == {"rotate_ip_freq": 61}


def test_rotate_city_post_true() -> None:
    client, fake = fake_client(Reply({"message": "Proxy server within the city will be changed soon."}, 202))
    assert client.client.rotate_city(3122) is True
    assert (fake.last().method, fake.last().path, fake.last().body) == (
        "POST",
        "client/v1/proxies/3122/rotate-city",
        None,
    )


def test_fingerprint_profiles_shared_is_400() -> None:
    client, fake = fake_client(
        Reply({"profiles": ["Windows 7", "Linux"], "current": None}),
        Reply(fixture("get_api_client_v1_proxies_order_fingerprint-profiles_flow_400"), 400),
    )
    assert client.client.fingerprint_profiles(5) == {"profiles": ["Windows 7", "Linux"], "current": None}
    assert fake.calls[0].path == "client/v1/proxies/5/fingerprint-profiles"
    with pytest.raises(Exception, match=r"Provider doesn't support fingerprint\.") as info:
        client.client.fingerprint_profiles(5)
    assert getattr(info.value, "status", None) == 400


def test_set_fingerprint_value_or_none() -> None:
    client, fake = fake_client(Reply(status=204), Reply(status=204))
    assert client.client.set_fingerprint(5, "Linux") is True
    assert client.client.set_fingerprint(5, None) is True
    assert [(c.method, c.path, c.body) for c in fake.calls] == [
        ("PUT", "client/v1/proxies/5/fingerprint", {"fingerprint": "Linux"}),
        ("PUT", "client/v1/proxies/5/fingerprint", {"fingerprint": None}),
    ]


def test_rotate_by_token_without_bearer_accepts_rotate_ip_url() -> None:
    token = "x" * 64
    client, fake = fake_client(
        Reply(fixture("get_api_client_v1_rotate_flow_202"), 202),
        Reply(fixture("get_api_client_v1_rotate_flow_202"), 202),
        Reply(fixture("get_api_client_v1_rotate_anon_422"), 422),
    )
    assert client.client.rotate(token) is True
    assert client.client.rotate(PROXY["rotate_ip_url"]) is True
    for call in fake.calls:
        assert (call.method, call.path, call.query) == ("GET", "client/v1/rotate", [("token", token)])
        assert "Authorization" not in call.headers
    with pytest.raises(ValidationError) as info:
        client.client.rotate("")
    assert info.value.status == 422
    assert fake.calls[2].query == []
