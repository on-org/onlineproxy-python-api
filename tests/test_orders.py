"""``client.orders`` through a fake transport with the captures as answers."""

from __future__ import annotations

import json

import pytest

from onlineproxy import HttpRequest, HttpResponse, NotFoundError, OnlineProxy, ValidationError

from .helpers import Reply, fake_client, fixture

RECOVERY = {
    "id": 7,
    "order_id": 3122,
    "replace_allowed": False,
    "state": "new",
    "precheck": None,
    "reboot": None,
    "postcheck": None,
    "replace": None,
    "replace_changes": None,
    "status": None,
    "ticket_id": None,
    "available_in": 0,
    "created_at": "2026-12-07T11:59:44.000000Z",
    "updated_at": "2026-12-07T11:59:44.000000Z",
}


def test_list_returns_the_whole_paginator() -> None:
    body = fixture("get_api_v1_orders_buyer_200")
    client, fake = fake_client(Reply(body), Reply(body))
    page = client.orders.list()
    assert page == body
    first = page["data"][0]
    assert (first["id"], first["proxy"], first["cashback"]) == (3122, {"id": 17836, "hostname": None}, None)
    assert page["links"]["next"] is None
    assert fake.calls[0].path == "v1/orders/buyer"
    client.orders.list(from_="2026-12-01T00:00:00Z", to="2026-12-31T00:00:00Z", page=2)
    assert [c.query for c in fake.calls] == [
        [],
        [("from", "2026-12-01T00:00:00Z"), ("to", "2026-12-31T00:00:00Z"), ("page", "2")],
    ]


def test_update_put_prolong_period_none_is_sent() -> None:
    body = fixture("put_api_v1_orders_order_flow_200")
    client, fake = fake_client(Reply(body), Reply(body))
    assert client.orders.update(3122, rotate_ip_freq=5, rotate_city_freq=0, prolong_period=7) == body["data"]
    assert (fake.calls[0].method, fake.calls[0].path) == ("PUT", "v1/orders/3122")
    assert fake.calls[0].body == {"rotate_ip_freq": 5, "rotate_city_freq": 0, "prolong_period": 7}
    client.orders.update(3122, prolong_period=None)
    assert fake.calls[1].body == {"prolong_period": None}


def test_rotate_returns_rotate_ip_available_in() -> None:
    client, fake = fake_client(Reply(fixture("post_api_v1_orders_order_rotate_flow_202"), 202))
    assert client.orders.rotate(3122) == {"rotate_ip_available_in": 60}
    assert (fake.last().method, fake.last().path) == ("POST", "v1/orders/3122/rotate")


def test_credentials_unwrapped_404_not_found() -> None:
    client, fake = fake_client(
        Reply(fixture("get_api_v1_orders_order_credentials_flow_200")),
        Reply(fixture("get_api_v1_orders_order_credentials_404"), 404),
    )
    assert client.orders.credentials(3122) == {
        "protocol": "socks5",
        "host": "192.0.2.10",
        "port": 28630,
        "login": "user123",
        "password": "pass123",
    }
    assert fake.calls[0].path == "v1/orders/3122/credentials"
    with pytest.raises(NotFoundError):
        client.orders.credentials(1)


def test_external_ip() -> None:
    client, fake = fake_client(Reply({"ip": "203.0.113.10"}))
    assert client.orders.external_ip(3122) == {"ip": "203.0.113.10"}
    assert fake.last().path == "v1/orders/3122/external-ip"


def test_vpn_config_content_type_filename_bytes() -> None:
    headers = {"Content-Type": "text/plain; charset=UTF-8", "Content-Disposition": 'attachment; filename="config.ovpn"'}
    client, fake = fake_client(Reply(raw="client\ndev tun\n", headers=headers))
    file = client.orders.vpn_config(3122)
    assert fake.last().path == "v1/orders/3122/vpn-config"
    assert fake.last().headers["Accept"] == "application/json"
    assert file == {"content_type": "text/plain", "filename": "config.ovpn", "bytes": b"client\ndev tun\n"}


def test_vpn_config_zip_byte_for_byte_json_error_maps() -> None:
    zip_bytes = bytes([0x50, 0x4B, 0x03, 0x04, 0xFF, 0x00])

    def transport(request: HttpRequest) -> HttpResponse:
        if request.url.endswith("/1/vpn-config"):
            headers = {
                "content-type": "application/zip",
                "content-disposition": 'attachment; filename="ovpn-config.zip"',
            }
            return HttpResponse(200, zip_bytes, headers)
        return HttpResponse(404, json.dumps(fixture("get_api_v1_orders_order_vpn-config_404")).encode())

    client = OnlineProxy("k", transport=transport)
    assert client.orders.vpn_config(1) == {
        "content_type": "application/zip",
        "filename": "ovpn-config.zip",
        "bytes": zip_bytes,
    }
    with pytest.raises(NotFoundError, match=r"Order not found\."):
        client.orders.vpn_config(2)


def test_change_protocol() -> None:
    change = {
        "id": 1,
        "order_id": 3122,
        "changes": {"protocol": {"from": "socks5", "to": "http"}},
        "created_at": "x",
        "updated_at": "x",
    }
    client, fake = fake_client(Reply({"data": change}, 201))
    assert client.orders.change_protocol(3122, "http") == change
    assert (fake.last().path, fake.last().body) == ("v1/orders/3122/protocol-change", {"protocol": "http"})


def test_recover() -> None:
    client, fake = fake_client(Reply({"data": RECOVERY}, 201))
    assert client.orders.recover(3122, replace_allowed=False) == RECOVERY
    assert (fake.last().path, fake.last().body) == ("v1/orders/3122/recover", {"replace_allowed": False})


def test_recovery() -> None:
    client, fake = fake_client(Reply({"data": RECOVERY}))
    assert client.orders.recovery(7) == RECOVERY
    assert (fake.last().method, fake.last().path) == ("GET", "v1/proxy-recoveries/7")


def test_feedback_and_422_from_capture() -> None:
    fb = {"id": 1, "order_id": 3122, "rating": True, "review": "Works fine", "created_at": "x", "updated_at": "x"}
    client, fake = fake_client(
        Reply({"data": fb}, 201), Reply(fixture("post_api_v1_orders_order_feedback_flow_422"), 422)
    )
    assert client.orders.feedback(3122, rating=True, review="Works fine") == fb
    assert fake.calls[0].path == "v1/orders/3122/feedback"
    assert fake.calls[0].body == {"rating": True, "review": "Works fine"}
    with pytest.raises(ValidationError) as info:
        client.orders.feedback(3122)
    assert info.value.errors == {"rating": ["The rating field must be true or false."]}
    assert fake.calls[1].body == {}
