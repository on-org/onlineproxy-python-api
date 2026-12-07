# Client API

> Balance, tariffs, buying one proxy, managing and rotating proxies — client.client.

The Client API (`https://onlineproxy.io/api/client/v1`) is the minimal integration: check prices, buy one proxy, manage it. A proxy here is the same object as an order in [`client.orders`](/orders): `proxy["id"]` works there too.

`ProxyFilter`: `{"geo_country"?, "geo_region"?, "geo_city"?, "geo_operator"?, "type"?: ["private" | "shared"], "protocol"?: ["http" | "socks5"]}` — lists, empty or absent = any value.

`Proxy`: `{id, login, password, protocol, host, port, geo_country, geo_city, geo_operator, private, rotate_ip_url, rotate_ip_freq, rotate_ip_freq_options, city_rotation, rotate_city_freq, start_at, stop_at}`. `login`/`password`/`geo_city`/`geo_operator` may be `None`; `rotate_ip_url` is `None` when the IP cannot be rotated on demand.

All methods can raise `AuthError` (401), `BannedError` (456), `RateLimitError` (429, 60 requests per minute) and `TransportError`.

## balance

Account balance in USD.

```python
def balance() -> Balance  # {"balance": str}
```

`balance` is a decimal string with 2 decimals, negative when below zero.

```python
balance = client.client.balance()["balance"]  # '97.50'
```

## filters

Filter values of the proxies available for purchase under the given filters.

```python
def filters(filters: ProxyFilter | None = None) -> AvailableFilters
```

`AvailableFilters`: `{geo_country: [str | None], geo_region: [str | None], geo_city: [{geo_city, geo_country}], geo_operator: [{geo_operator, geo_country}], type, protocol}`. The server may send any list as an object with numeric keys (`{"0": "RU", "2": "BG"}`); the client always returns lists, in order.

```python
cities = client.client.filters({"geo_country": ["DE"]})["geo_city"]
```

Errors: `ValidationError` for malformed filters.

## tariffs

Purchase periods under the filters with their current minimum price.

```python
def tariffs(filters: ProxyFilter | None = None) -> list[Tariff]  # [{"period": int, "price": str}]
```

`[]` when nothing is available. Pass `period` and `price` unchanged to `order`.

```python
tariffs = client.client.tariffs({"geo_country": ["DE"], "type": ["private"]})
```

## order

Buys one proxy and charges the balance. Not idempotent: each call buys a new proxy.

```python
def order(*, period: int, price: str, filters: OrderFilter | None = None) -> Proxy
```

<table>
<thead>
  <tr>
    <th>
      Param
    </th>
    
    <th>
      Type
    </th>
    
    <th>
      Description
    </th>
  </tr>
</thead>

<tbody>
  <tr>
    <td>
      <code>
        filters
      </code>
    </td>
    
    <td>
      <code>
        OrderFilter
      </code>
    </td>
    
    <td>
      <code>
        ProxyFilter
      </code>
      
       plus <code>
        "city_rotation": bool
      </code>
      
       (<code>
        True
      </code>
      
       — only proxies with city rotation). Use the same filters as for <code>
        tariffs
      </code>
      
      .
    </td>
  </tr>
  
  <tr>
    <td>
      <code>
        period
      </code>
    </td>
    
    <td>
      <code>
        int
      </code>
    </td>
    
    <td>
      Days, a <code>
        period
      </code>
      
       of <code>
        tariffs()
      </code>
      
      .
    </td>
  </tr>
  
  <tr>
    <td>
      <code>
        price
      </code>
    </td>
    
    <td>
      <code>
        str
      </code>
    </td>
    
    <td>
      Must equal the current <code>
        price
      </code>
      
       of that period for the same filters (higher too is refused).
    </td>
  </tr>
</tbody>
</table>

```python
proxy = client.client.order(filters={"geo_country": ["DE"]}, period=1, price="2.50")
```

Errors: `ApiError` 400 `No proxies available to order` (nothing matches, or the price is not the current one) or `Low Balance`; `ValidationError` (a missing period, a price that is not a string).

## proxies

Your proxies, without pagination, in no guaranteed order.

```python
def proxies(*, expired: bool | None = None) -> list[Proxy]
```

Default: active proxies. `expired=True`: only finished ones (expired or refunded). Proxies of auto-renewal orders that have not started are in neither list.

```python
active = client.client.proxies()
finished = client.client.proxies(expired=True)
```

## proxy

One proxy, in any state.

```python
def proxy(id: int, /) -> Proxy
```

```python
proxy = client.client.proxy(id)
```

Errors: `NotFoundError`, `AuthError` 403 (another account's proxy).

## update_proxy

Changes the automatic IP and city rotation frequency. `0` disables it.

```python
def update_proxy(id: int, /, *, rotate_ip_freq: int | None = None, rotate_city_freq: Literal[0, 2, 8, 12, 24] | None = None) -> Proxy
```

<table>
<thead>
  <tr>
    <th>
      Param
    </th>
    
    <th>
      Type
    </th>
    
    <th>
      Description
    </th>
  </tr>
</thead>

<tbody>
  <tr>
    <td>
      <code>
        rotate_ip_freq
      </code>
    </td>
    
    <td>
      <code>
        int
      </code>
    </td>
    
    <td>
      Minutes, 0–60. Non-zero needs <code>
        rotate_ip_url
      </code>
      
      .
    </td>
  </tr>
  
  <tr>
    <td>
      <code>
        rotate_city_freq
      </code>
    </td>
    
    <td>
      <code>
        0 | 2 | 8 | 12 | 24
      </code>
    </td>
    
    <td>
      Hours. Non-zero needs <code>
        city_rotation
      </code>
      
      .
    </td>
  </tr>
</tbody>
</table>

```python
proxy = client.client.update_proxy(id, rotate_ip_freq=5)
```

Errors: `ValidationError` (out of range, unsupported rotation), `ApiError` 400 `Proxy expired.`, `NotFoundError`.

## rotate_city

Queues a change of the proxy server within the same city. Once per 180 s per proxy.

```python
def rotate_city(id: int, /) -> bool  # True
```

```python
client.client.rotate_city(id)
```

Errors: `RateLimitError` (cooldown; `retry_after` holds the seconds left), `ApiError` 400 (no city rotation, or not active).

## fingerprint_profiles

TCP-fingerprint profiles a private proxy supports, and the current one.

```python
def fingerprint_profiles(id: int, /) -> FingerprintProfiles  # {"profiles": [str], "current": str | None}
```

```python
profiles = client.client.fingerprint_profiles(id)
print(profiles["profiles"], profiles["current"])
```

Errors: `ApiError` 400 `Provider doesn't support fingerprint.` (shared proxy or provider without fingerprints).

## set_fingerprint

Sets the TCP-fingerprint profile, or resets it to the provider default with `None`.

```python
def set_fingerprint(id: int, value: str | None, /) -> bool  # True
```

```python
client.client.set_fingerprint(id, "Windows 7")
client.client.set_fingerprint(id, None)
```

Errors: `ValidationError` (`Invalid fingerprint value.`), `ApiError` 400 (not active, provider error).

## rotate

Queues an IP rotation of the proxy. Once per 120 s per proxy. Authorized by the proxy's rotation token, not by the API token: no `Authorization` header is sent.

```python
def rotate(token_or_url: str) -> bool  # True
```

Pass the whole `rotate_ip_url` or its `token` value. Anyone with that URL can rotate the IP: keep it secret.

```python
proxy = client.client.proxy(id)
if proxy["rotate_ip_url"]:
    client.client.rotate(proxy["rotate_ip_url"])
```

`True` means the rotation is queued, not done. Errors: `RateLimitError` (cooldown), `ApiError` 400 `Proxy expired or doesn't exist.`, `ValidationError` (a missing or malformed token).
