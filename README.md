# onlineproxy-python-api

[![PyPI](https://img.shields.io/pypi/v/onlineproxy.svg)](https://pypi.org/project/onlineproxy/)
[![CI](https://github.com/on-org/onlineproxy-python-api/actions/workflows/ci.yml/badge.svg)](https://github.com/on-org/onlineproxy-python-api/actions/workflows/ci.yml)

Typed Python client for the [OnlineProxy](https://onlineproxy.io) API: buy mobile proxies, manage and rotate them.
Zero runtime dependencies (standard library `urllib`), Python 3.9+, type hints (`py.typed`).

```bash
pip install onlineproxy
```

```python
import os

from onlineproxy import OnlineProxy

client = OnlineProxy(os.environ["ONLINEPROXY_KEY"])

balance = client.client.balance()["balance"]
tariffs = client.client.tariffs({"geo_country": ["DE"]})
if tariffs:
    proxy = client.client.order(filters={"geo_country": ["DE"]}, period=tariffs[0]["period"], price=tariffs[0]["price"])
    print(f"balance {balance} USD, proxy {proxy['host']}:{proxy['port']}")
    if proxy["rotate_ip_url"]:
        client.client.rotate(proxy["rotate_ip_url"])
```

## Testing

`MockOnlineProxy` is a built-in offline fake of the API: test your integration without network, token or money.
More in the [testing guide](https://on-org.github.io/onlineproxy-python-api/testing).

```python
from onlineproxy import MockOnlineProxy, RateLimitError

mock = MockOnlineProxy(balance="10.00")
client = mock.client()

proxy = client.client.order(filters={"geo_country": ["DE"]}, period=1, price="2.50")
assert mock.balance() == "7.50"
url = proxy["rotate_ip_url"]
assert url
client.client.rotate(url)
try:
    client.client.rotate(url)  # 120 s cooldown
    raise AssertionError("expected RateLimitError")
except RateLimitError as error:
    assert error.retry_after == 120
mock.advance_clock(120)
assert client.client.rotate(url) is True
```

Documentation: **https://on-org.github.io/onlineproxy-python-api/** · Changes: [CHANGELOG.md](CHANGELOG.md) · License: Apache-2.0
