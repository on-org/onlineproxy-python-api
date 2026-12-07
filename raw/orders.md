# Orders

> Bought orders — list, settings, rotation, credentials, VPN config, protocol change, recovery, feedback — client.orders.

An order is a bought proxy; its `id` is the proxy `id` of the [Client API](/client).

`Order`: `{id, proxy_id, user_id, login, password, protocol, host, port, ip_version, private, geo_country, geo_region, geo_city, geo_operator, rotate_ip_token, rotate_ip_freq, ip_rotated_at, city_rotation, rotate_city_freq, city_rotated_at, credentials_changed_at, credentials_change_seen_at, fingerprint, price, fee, income, bonus, prolong_period, prolong_status, prolong_order_id, period, batch_order_id, stop_at, created_at, updated_at}`. Money fields are decimal strings.

All methods can raise `AuthError` (401, or 403 for another account's order), `NotFoundError`, `BannedError`, `RateLimitError` and `TransportError`.

## list

Your orders, newest first, 15 per page.

```python
def list(*, from_: str | None = None, to: str | None = None, page: int | None = None) -> Page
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
        from_
      </code>
      
      , <code>
        to
      </code>
    </td>
    
    <td>
      <code>
        str
      </code>
    </td>
    
    <td>
      Creation time bounds, inclusive (sent as <code>
        from
      </code>
      
       / <code>
        to
      </code>
      
      ). Prefer ISO-8601 with an offset: a value without one is read as UTC+3.
    </td>
  </tr>
  
  <tr>
    <td>
      <code>
        page
      </code>
    </td>
    
    <td>
      <code>
        int
      </code>
    </td>
    
    <td>
      From 1.
    </td>
  </tr>
</tbody>
</table>

`Page`: `{data: [BuyerOrder], links: {first, last, prev, next}, meta: {current_page, from, last_page, links, path, per_page, to, total}}`. `BuyerOrder` is `Order` plus `proxy`, `cashback`, `debit_bonus_transaction`, `credit_bonus_transaction`.

```python
page = client.orders.list(page=1)
print(f"{page['meta']['total']} orders")
```

## update

Changes rotation intervals and auto-renewal; omitted arguments keep their values.

```python
def update(id: int, /, *, rotate_ip_freq: int | None = None, rotate_city_freq: Literal[0, 2, 8, 12, 24] | None = None, prolong_period: int | None = UNSET) -> Order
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
      Minutes, 0–60; <code>
        0
      </code>
      
       — off.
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
      Hours; <code>
        0
      </code>
      
       — off.
    </td>
  </tr>
  
  <tr>
    <td>
      <code>
        prolong_period
      </code>
    </td>
    
    <td>
      <code>
        int | None
      </code>
    </td>
    
    <td>
      Auto-renewal period, days; <code>
        None
      </code>
      
       turns it off (omit the argument to keep it).
    </td>
  </tr>
</tbody>
</table>

```python
order = client.orders.update(id, prolong_period=30)
```

Errors: `ValidationError` (`The selected renewal period is not available.`, `Renewal is not available.`), `ApiError` 400 `Proxy expired.`.

## rotate

Queues an IP rotation. Once per 60 s per order.

```python
def rotate(id: int, /) -> OrderRotation  # {"rotate_ip_available_in": int}
```

```python
wait = client.orders.rotate(id)["rotate_ip_available_in"]
```

Errors: `RateLimitError` (cooldown), `ApiError` 400 (no IP rotation, or not active).

## credentials

Current connection settings of an active order. 10 requests per minute per user.

```python
def credentials(id: int, /) -> Credentials  # {protocol, host, port, login, password}
```

```python
creds = client.orders.credentials(id)
print(f"{creds['login']}:{creds['password']}@{creds['host']}:{creds['port']}")
```

Errors: `ApiError` 400 `Order is not on sale`.

## external_ip

The IP address seen through the proxy. Can take about 10 s.

```python
def external_ip(id: int, /) -> ExternalIp  # {"ip": str}
```

```python
ip = client.orders.external_ip(id)["ip"]
```

Errors: `ApiError` 400 (not active, IP not determined).

## vpn_config

Downloads the OpenVPN configuration of an active order whose provider supports it.

```python
def vpn_config(id: int, /) -> VpnConfig  # {"content_type": str, "filename": str | None, "bytes": bytes}
```

`content_type` is `text/plain` (a `config.ovpn`) or `application/zip`, depending on the provider.

```python
from pathlib import Path

file = client.orders.vpn_config(id)
Path(file["filename"] or "config.ovpn").write_bytes(file["bytes"])
```

Errors: `ApiError` 400 (not active, no VPN), `ApiError` 500 (invalid provider answer).

## change_protocol

Switches the proxy to another protocol, at most twice per order. Credentials or even the proxy may change: apply the `to` values.

```python
def change_protocol(id: int, protocol: Literal["http", "socks5"], /) -> ProtocolChange
```

`ProtocolChange`: `{id, order_id, changes: {protocol?, login?, password?, host?, port?, proxy_id?}, created_at, updated_at}`, each change `{"from": …, "to": …}`.

```python
changes = client.orders.change_protocol(id, "socks5")["changes"]
```

Errors: `ApiError` 400 `Protocol change is not available.`, `RateLimitError` (a change in progress, `retry_after=None`), `ValidationError`.

## recover

Queues a recovery of a non-working private proxy: health check, reboot, check again and, with `replace_allowed`, a replacement.

```python
def recover(id: int, /, *, replace_allowed: bool) -> ProxyRecovery
```

`ProxyRecovery`: `{id, order_id, replace_allowed, state, precheck, reboot, postcheck, replace, replace_changes, status, ticket_id, available_in, created_at, updated_at}`. `status` is `None` while in progress.

```python
recovery = client.orders.recover(id, replace_allowed=False)
```

Errors: `ApiError` 400 `Recovery is not supported.` / `Order is not on sale`, `RateLimitError` (the previous recovery is not finished, or the reboot interval).

## recovery

A recovery; poll it until `status` is not `None`.

```python
def recovery(recovery_id: int, /) -> ProxyRecovery
```

```python
status = client.orders.recovery(7)["status"]
```

Errors: `NotFoundError` `ProxyRecovery not found.`.

## feedback

Creates the order feedback, or updates it; omitted arguments keep their values.

```python
def feedback(id: int, /, *, rating: bool | None = None, review: str | None = None) -> Feedback
```

`Feedback`: `{id, order_id, rating, review, created_at, updated_at}`. `review` is 4–255 characters.

```python
client.orders.feedback(id, rating=True, review="Stable and fast")
```

Errors: `ValidationError`.
