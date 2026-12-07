"""``client.sale`` through a fake transport with the captures as answers."""

from __future__ import annotations

from .helpers import Reply, fake_client, fixture

ORDER = fixture("put_api_v1_orders_order_flow_200")["data"]
SALE_FILTERS = {
    "geo_country": ["DE"],
    "geo_region": [],
    "geo_city": [],
    "geo_operator": [],
    "type": ["private"],
    "protocol": [],
    "city_rotation": False,
}


def test_catalog_without_token_no_data_wrapper() -> None:
    body = fixture("get_api_v1_sale_catalog_anon_200")
    client, fake = fake_client(Reply(body))
    catalog = client.sale.catalog()
    assert catalog == body
    assert [p["period"] for p in catalog[0]["periods"]] == [1, 7, 30]
    assert fake.last().path == "v1/sale/catalog"
    assert "Authorization" not in fake.last().headers


def test_countries_without_token_unwrapped() -> None:
    client, fake = fake_client(Reply(fixture("get_api_v1_sale_countries_anon_200")))
    assert client.sale.countries() == ["AD", "AE", "AF"]
    assert fake.last().path == "v1/sale/countries"
    assert "Authorization" not in fake.last().headers


def test_pools_with_filters_period_city_rotation() -> None:
    client, fake = fake_client(Reply(fixture("get_api_v1_sale_pools_200")))
    pools = client.sale.pools({"type": ["shared", "private"]}, period=1, city_rotation=True)
    assert pools[2] == {"filters": {"geo_country": "US", "type": "private"}, "count": 2, "price": "4.00", "period": 1}
    assert fake.last().headers["Authorization"] == "Bearer test-key"
    assert fake.last().query == [("type[]", "shared"), ("type[]", "private"), ("period", "1"), ("city_rotation", "1")]


def test_offer_filters_nested_type_single() -> None:
    client, fake = fake_client(Reply(fixture("get_api_v1_sale_offer_200")))
    offer = client.sale.offer(filters={"type": "shared", "geo_city": ["Kyiv"]}, period=7, price="3.25", count=1)
    assert offer["geo_city"] == ["Kyiv"]
    assert offer["rotate"] == {"configurable": False, "freq": [3]}
    assert offer["vpn"] is False
    assert fake.last().path == "v1/sale/offer"
    assert fake.last().query == [
        ("filters[geo_city][]", "Kyiv"),
        ("filters[type]", "shared"),
        ("period", "7"),
        ("price", "3.25"),
        ("count", "1"),
    ]


def test_order_many_unwrapped_order() -> None:
    client, fake = fake_client(Reply({"data": ORDER}, 201), Reply({"data": ORDER}, 201))
    assert client.sale.order_many(filters={"geo_country": ["DE"]}, period=1, price="2.50") == ORDER
    assert (fake.calls[0].method, fake.calls[0].path) == ("POST", "v1/sale/order")
    assert fake.calls[0].body == {"filters": {"geo_country": ["DE"]}, "period": 1, "price": "2.50"}
    client.sale.order_many(period=7, price="1.00", proxy_id=9, referrer_shop_id="shop1", filters={"type": ["private"]})
    assert fake.calls[1].body == {
        "filters": {"type": ["private"]},
        "period": 7,
        "price": "1.00",
        "proxy_id": 9,
        "referrer_shop_id": "shop1",
    }


def test_batch_order() -> None:
    batch = {
        "id": 4,
        "user_id": 1,
        "filters": SALE_FILTERS,
        "period": 7,
        "price": "12.00",
        "count": 3,
        "status": "new",
        "created_at": "x",
        "updated_at": "x",
    }
    client, fake = fake_client(Reply({"data": batch}, 201))
    assert client.sale.batch_order(filters={"geo_country": ["DE"]}, period=7, price="12.00", count=3) == batch
    assert fake.last().path == "v1/sale/batchOrder"
    assert fake.last().body == {"filters": {"geo_country": ["DE"]}, "period": 7, "price": "12.00", "count": 3}


def test_subscribe() -> None:
    sub = {
        "id": 2,
        "user_id": 1,
        "email": "me@example.com",
        "filters": SALE_FILTERS,
        "period": None,
        "check_at": None,
        "satisfied_at": None,
        "created_at": "x",
        "updated_at": "x",
    }
    client, fake = fake_client(Reply({"data": sub}, 201))
    assert client.sale.subscribe(filters={"geo_country": ["DE"]}, email="me@example.com") == sub
    assert fake.last().path == "v1/sale/order/subscriptions"
    assert fake.last().body == {"filters": {"geo_country": ["DE"]}, "email": "me@example.com"}


def test_deferred_orders_status_and_recent() -> None:
    client, fake = fake_client(Reply(fixture("get_api_v1_deferred-orders_200")), Reply({"data": []}))
    assert client.sale.deferred_orders() == []
    client.sale.deferred_orders(status="pending", recent=True)
    assert fake.calls[0].path == "v1/deferred-orders"
    assert [c.query for c in fake.calls] == [[], [("status", "pending"), ("recent", "1")]]


def test_create_deferred_order() -> None:
    deferred = {"id": 3, "status": "new", "price": "2.50"}
    client, fake = fake_client(Reply({"data": deferred}, 201))
    assert client.sale.create_deferred_order(period=1, price="2.50") == deferred
    assert (fake.last().method, fake.last().path, fake.last().body) == (
        "POST",
        "v1/deferred-orders",
        {"period": 1, "price": "2.50"},
    )
