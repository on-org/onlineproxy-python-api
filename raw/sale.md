# Sale

> Catalog, pools, purchases, batch orders, stock subscriptions and deferred orders — client.sale.

The sale part of the cabinet API (`https://onlineproxy.io/api/v1`). Prices are grouped into pools: one per period, country, type and price. Buy at a pool `price` exactly.

`OrderFilter`: `{"geo_country"?, "geo_region"?, "geo_city"?, "geo_operator"?, "type"?, "protocol"?, "city_rotation"?}` — lists (empty = any) plus a boolean. The server echoes stored filters as `SaleFilters` (`{"geo_country": [], …, "city_rotation": False}`, every key present).

All methods except `catalog` and `countries` need a token and can raise `AuthError`, `BannedError`, `RateLimitError` (120 requests per minute) and `TransportError`.

## catalog

Public price overview per country. No token needed.

```python
def catalog() -> list[CatalogItem]
```

`CatalogItem`: `{country, types: [{"type": "shared", price}, {"type": "private", price}], periods: [{period: 1 | 7 | 30, types}]}`. `price` is `None` when not in stock.

```python
catalog = client.sale.catalog()
```

## countries

Country codes enabled for the catalog, sorted. No token needed. Not the list of countries in stock.

```python
def countries() -> list[str]
```

```python
codes = client.sale.countries()  # ['AD', 'AE', …]
```

## pools

Sale pools with the stock at each price.

```python
def pools(filters: ProxyFilter | None = None, *, period: Literal[1, 7, 14, 30] | None = None, city_rotation: bool | None = None) -> list[Pool]
```

`Pool`: `{filters: {geo_country, type}, count, price, period}`.

```python
pools = client.sale.pools({"geo_country": ["DE"]}, period=7)
```

Errors: `ValidationError`.

## offer

What `count` purchases of a pool would get. Here `filters["type"]` is a single value.

```python
def offer(*, filters: OfferFilter, period: Literal[1, 7, 14, 30], price: str, count: int) -> Offer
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
        OfferFilter
      </code>
    </td>
    
    <td>
      <code>
        OrderFilter
      </code>
      
       with a required single <code>
        "type": "private" | "shared"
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
        1 | 7 | 14 | 30
      </code>
    </td>
    
    <td>
      Days.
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
      A pool price.
    </td>
  </tr>
  
  <tr>
    <td>
      <code>
        count
      </code>
    </td>
    
    <td>
      <code>
        int
      </code>
    </td>
    
    <td>
      1–10.
    </td>
  </tr>
</tbody>
</table>

`Offer`: `{geo_city: [str], geo_operator: [str], rotate: {configurable, freq} | None, network: ["3g" | "4g" | "5g"], vpn, fingerprint_supported}`.

```python
offer = client.sale.offer(filters={"type": "shared", "geo_country": ["US"]}, period=7, price="5.00", count=2)
```

Errors: `ApiError` 400 `No proxies available to order` (no pool at this price or not enough stock), `ValidationError`.

## order_many

Buys one proxy from a pool and debits the balance (bonus balance first, up to 30 % of the price). Synchronous: returns the created order. The name is kept for parity with the other SDKs.

```python
def order_many(*, period: Literal[1, 7, 14, 30], price: str, filters: OrderFilter | None = None, proxy_id: int | None = None, referrer_shop_id: str | None = None) -> Order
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
      Pool filters.
    </td>
  </tr>
  
  <tr>
    <td>
      <code>
        period
      </code>
      
      , <code>
        price
      </code>
    </td>
    
    <td>
      
    </td>
    
    <td>
      The pool's period and exact price.
    </td>
  </tr>
  
  <tr>
    <td>
      <code>
        proxy_id
      </code>
      
      , <code>
        referrer_shop_id
      </code>
    </td>
    
    <td>
      <code>
        int
      </code>
      
      , <code>
        str
      </code>
    </td>
    
    <td>
      Showcase purchase of a seller's proxy: both together.
    </td>
  </tr>
</tbody>
</table>

```python
order = client.sale.order_many(filters={"geo_country": ["DE"]}, period=1, price="2.50")
```

Errors: `ApiError` 400 `Insufficient funds.` / `No proxies available to order`, `ApiError` with `status` 200 for a billing error (`Payment not found!`), `ValidationError`.

## batch_order

Queues the purchase of 2–10 proxies from one pool. A background job buys them; the created orders carry `batch_order_id`.

```python
def batch_order(*, period: Literal[1, 7, 14, 30], price: str, count: int, filters: OrderFilter | None = None) -> BatchOrder
```

`BatchOrder`: `{id, user_id, filters, period, price, count, status, created_at, updated_at}`; `status` is `new` in this answer.

```python
batch = client.sale.batch_order(filters={"geo_country": ["US"]}, period=7, price="5.00", count=3)
```

Errors: `ApiError` 400 `Insufficient funds.` / `No proxies available to order`, `ApiError` status 200 (billing), `ValidationError`.

## subscribe

E-mail notification once matching proxies are in stock.

```python
def subscribe(*, email: str, filters: OrderFilter | None = None, period: Literal[1, 7, 14, 30] | None = None) -> Subscription
```

An identical open subscription is returned unchanged. `Subscription`: `{id, user_id, email, filters, period, check_at, satisfied_at, created_at, updated_at}`.

```python
sub = client.sale.subscribe(filters={"geo_country": ["FR"]}, email="me@example.com")
```

Errors: `ApiError` 400 `Proxy in stock` (buy instead), `RateLimitError` with `retry_after=None` at 25 subscriptions, `ValidationError`.

## deferred_orders

Your deferred orders, not paginated.

```python
def deferred_orders(*, status: DeferredOrderStatus | None = None, recent: bool | None = None) -> list[DeferredOrder]
```

`recent=True` — only those updated within 30 minutes. `status`: `new`, `pending`, `success`, `missing`, `low_balance`, `failed`, `expired`.

```python
pending = client.sale.deferred_orders(status="pending")
```

## create_deferred_order

Saves a purchase to run after a balance top-up that references its id. No balance check, no debit now.

```python
def create_deferred_order(*, period: Literal[1, 7, 14, 30], price: str, filters: OrderFilter | None = None, proxy_id: int | None = None, referrer_shop_id: str | None = None) -> DeferredOrder
```

`DeferredOrder`: `{id, user_id, payment_order_id, shop_user_id, proxy_id, filters, period, price, test_allow_real, status, order_id, created_at, updated_at}`.

```python
deferred = client.sale.create_deferred_order(filters={"geo_country": ["DE"]}, period=30, price="40.00")
```

Errors: `ApiError` 400 `No proxies available to order` (no pool at this price), `ValidationError`.
