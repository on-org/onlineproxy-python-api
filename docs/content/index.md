---
title: onlineproxy-python-api
description: Typed, zero-dependency Python client for the OnlineProxy API — buy mobile proxies, manage and rotate them.
---

## Install

Python 3.9 or newer. The PyPI package is `onlineproxy`; it uses only the standard library (`urllib`, `json`) and ships type hints (`py.typed`).

::code-group
```bash [pip]
pip install onlineproxy
```

```bash [uv]
uv add onlineproxy
```
::

## Quick start

Check the balance, pick a tariff, buy a proxy, rotate its IP.

```python
import os

from onlineproxy import OnlineProxy, OrderFilter

client = OnlineProxy(os.environ["ONLINEPROXY_KEY"])

print(f"balance: {client.client.balance()['balance']} USD")

filters: OrderFilter = {"geo_country": ["DE"], "type": ["private"]}
tariffs = client.client.tariffs(filters)
if not tariffs:
    raise SystemExit("nothing on sale")

# The price must be the current tariff price; the balance is charged.
proxy = client.client.order(filters=filters, period=tariffs[0]["period"], price=tariffs[0]["price"])
print(f"{proxy['protocol']}://{proxy['login']}:{proxy['password']}@{proxy['host']}:{proxy['port']}")

if proxy["rotate_ip_url"]:
    client.client.rotate(proxy["rotate_ip_url"])
```

The client is synchronous. Results are plain dicts typed as `TypedDict`s (`Proxy`, `Tariff`, …), so editors and mypy know the keys.

## Client options

```python
from onlineproxy import OnlineProxy

client = OnlineProxy("your-token", lang="en", timeout=15)
```

| Option | Type | Default | Description |
|---|---|---|---|
| `api_key` | `str \| None` | `None` | First positional argument. API token (`<id>\|<secret>`), sent as `Authorization: Bearer <api_key>`, never in the URL. Not needed for `client.rotate`, `sale.catalog`, `sale.countries`. |
| `base_url` | `str` | `https://onlineproxy.io/api/` | API root; the client appends `client/v1/…` or `v1/…`. Trailing slash optional. |
| `lang` | `str \| None` | `None` | Language of server messages (`lang` query parameter), e.g. `en`, `ru`. Unset: the account language. |
| `timeout` | `float` | `30` | Per-request timeout, seconds. |
| `transport` | `Transport` | `urllib_transport` | Sends the HTTP requests: a custom TLS setup, a proxy, or a fake in tests. |

Every request sends `Accept: application/json` and `User-Agent: onlineproxy-python-api/<version>`.

A `Transport` is a callable `HttpRequest -> HttpResponse` (`status`, `body`, `headers`); it returns every HTTP status and raises `OSError` on network errors. For a custom TLS context:

```python
import functools
import ssl

from onlineproxy import OnlineProxy, urllib_transport

context = ssl.create_default_context(cafile="corporate-ca.pem")
client = OnlineProxy("your-token", transport=functools.partial(urllib_transport, context=context))
```

Sections: [`client.client`](/client) (Client API: buy one proxy, manage, rotate), [`client.sale`](/sale) (catalog, pools, batch and deferred purchases), [`client.orders`](/orders) (bought orders), [`client.account`](/account) (balances, config). Offline testing: [MockOnlineProxy](/testing).

Returned dicts keep the server's snake_case field names and its types: money is a decimal string (`"2.50"`) — never a float — except `account.payment()` amounts and `account.fee()["percent"]`, which the server sends as numbers; dates are ISO-8601 strings. The `{"data": …}` wrapper of the `v1` API is removed, except for the paginated `orders.list()`. The lists of `client.filters()` are always lists (the server may send objects with numeric keys).

Inputs use the same snake_case names: filters are `{"geo_country": [...], "geo_region": [...], "geo_city": [...], "geo_operator": [...], "type": [...], "protocol": [...]}` (lists; empty = any), plus `"city_rotation"` for purchases. An unknown filter key raises `TypeError` before anything is sent. Path ids are positional and must be positive integers (`TypeError` otherwise).

## Error handling

Every error extends `OnlineProxyError`. Branch on the class or `status`, never on `message`: it is localized.

| Class | When | Fields |
|---|---|---|
| `ApiError` | Any error answer: 400 business refusals, 500, and HTTP 200 `{"error": "…"}` (billing errors of `sale.order_many`, `sale.batch_order`, `account.check_balance`). | `status`, `message`, `errors`, `body` |
| `AuthError` | 401 (missing or wrong token, API access disabled, IP not allowed) or 403 (another account's resource). Subclass of `ApiError`. | as `ApiError` |
| `BannedError` | 456: the account is banned. Subclass of `ApiError`. | as `ApiError` |
| `NotFoundError` | 404: unknown id. Subclass of `ApiError`. | as `ApiError` |
| `ValidationError` | 422; `errors` maps a field path (`filters.type`) to messages. Subclass of `ApiError`. | as `ApiError` |
| `RateLimitError` | 429: rate limit (60/min Client API, 120/min `v1`) or a per-proxy cooldown. Subclass of `ApiError`. | `retry_after` (seconds, `None` without `Retry-After`) |
| `TransportError` | Network error, request timeout, or a body that is not JSON. | `status` (`None` without a response), `body` (first 500 chars) |

```python
import os

from onlineproxy import OnlineProxy, RateLimitError, ValidationError

client = OnlineProxy(os.environ["ONLINEPROXY_KEY"])

try:
    client.orders.rotate(3122)
except RateLimitError as error:
    print(f"retry in {error.retry_after or 60} s")
except ValidationError as error:
    print(error.errors)
```
