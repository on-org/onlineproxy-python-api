"""Opt-in integration test against a LOCAL backend, read-only calls only. Skipped unless both are set:
  ONLINEPROXY_IT_BASE=http://onlinesim-mobile-proxy-reseller.test/api/  ONLINEPROXY_IT_KEY=<token>
A non-local host is refused.
"""

from __future__ import annotations

import functools
import os
import re
import ssl
from urllib.parse import urlsplit

import pytest

from onlineproxy import AuthError, OnlineProxy, urllib_transport

BASE = os.environ.get("ONLINEPROXY_IT_BASE", "")
KEY = os.environ.get("ONLINEPROXY_IT_KEY", "")
ENABLED = bool(BASE and KEY)

if ENABLED:
    host = urlsplit(BASE).hostname or ""
    if not (host in ("localhost", "127.0.0.1") or host.endswith((".test", ".localhost"))):
        raise RuntimeError(f"refusing non-local integration host {host}")

# Test-only transport: local backends use a self-signed certificate. Not part of the SDK API.
_insecure = ssl.create_default_context()
_insecure.check_hostname = False
_insecure.verify_mode = ssl.CERT_NONE
insecure_transport = functools.partial(urllib_transport, context=_insecure)

pytestmark = pytest.mark.skipif(not ENABLED, reason="set ONLINEPROXY_IT_BASE and ONLINEPROXY_IT_KEY")


@pytest.fixture(scope="module")
def client() -> OnlineProxy:
    return OnlineProxy(KEY, base_url=BASE, transport=insecure_transport)


def test_balance(client: OnlineProxy) -> None:
    assert re.fullmatch(r"-?\d+\.\d{2}", client.client.balance()["balance"])


def test_filters_every_list_is_a_list(client: OnlineProxy) -> None:
    for value in client.client.filters().values():
        assert isinstance(value, list)


def test_tariffs(client: OnlineProxy) -> None:
    for tariff in client.client.tariffs():
        assert re.fullmatch(r"\d+\.\d{2}", tariff["price"])


def test_proxies(client: OnlineProxy) -> None:
    assert isinstance(client.client.proxies(), list)


def test_orders_list(client: OnlineProxy) -> None:
    assert client.orders.list()["meta"]["per_page"] == 15


def test_account_payment_periods_fee(client: OnlineProxy) -> None:
    assert "payment" in client.account.payment()
    assert isinstance(client.account.periods(), list)
    assert isinstance(client.account.fee()["percent"], (int, float))


def test_catalog_and_countries_without_token() -> None:
    anon = OnlineProxy(base_url=BASE, transport=insecure_transport)
    assert isinstance(anon.sale.catalog(), list)
    assert isinstance(anon.sale.countries(), list)


def test_wrong_token_is_auth_error() -> None:
    with pytest.raises(AuthError):
        OnlineProxy("0|wrong", base_url=BASE, transport=insecure_transport).client.balance()
