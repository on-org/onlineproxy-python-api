# Account

> Money and bonus balances, purchase check, rental periods and the service fee — client.account.

All methods can raise `AuthError`, `BannedError`, `RateLimitError` and `TransportError`.

## payment

Money and bonus balances.

```python
def payment() -> Balances  # {"payment": Payment | None, "bonus": Bonus | None}
```

`Payment`: `{id, id_user, spent, income_usd, income_now, created_at, updated_at, balance}` — the amounts are JSON **numbers** here, unlike everywhere else. `Bonus`: `{id, user_id, balance, created_at, updated_at}` with `balance` a decimal string; `None` until the first bonus. For the money balance as a string use [`client.balance()`](/client#balance).

```python
balances = client.account.payment()
print(balances["payment"], balances["bonus"])
```

## check_balance

Whether the balances cover `count` proxies at `price` each, and how the payment would be split (bonus balance first).

```python
def check_balance(price: str, count: int) -> BalanceCheck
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
        price
      </code>
    </td>
    
    <td>
      <code>
        str
      </code>
    </td>
    
    <td>
      Price of one proxy, USD.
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

`BalanceCheck`: `{enough, lack, bonus_usage, bonus_left, bonus_credit, balance_usage, balance_left}`, amounts as decimal strings.

```python
check = client.account.check_balance("2.50", 3)
if not check["enough"]:
    print(f"top up {check['lack']} USD")
```

Errors: `ValidationError`, `ApiError` with `status` 200 for a billing error (`Payment not found!`).

## periods

Rental periods in days. Deprecated by the server: prefer [`sale.pools()`](/sale#pools).

```python
def periods() -> list[int]
```

```python
periods = client.account.periods()  # [1, 7, 14, 30]
```

## fee

The service fee included in catalog prices: `percent` of the price, at least `min`. Purchases below `min` are refused.

```python
def fee() -> Fee  # {"percent": float, "min": str}
```

```python
fee = client.account.fee()
print(fee["percent"], fee["min"])
```
