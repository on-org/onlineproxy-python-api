# Changelog
All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [1.0.0]

First release. A port of `onlinesim-python-api` to the OnlineProxy API, with the semantics of `onlineproxy-js-api` 2.0.0.

### Added
- `OnlineProxy(api_key, *, base_url, lang, timeout, transport)` with four sections: `client.client` (Client API: `balance`, `filters`, `tariffs`, `order`, `proxies`, `proxy`, `update_proxy`, `rotate_city`, `fingerprint_profiles`, `set_fingerprint`, `rotate`), `client.sale` (`catalog`, `countries`, `pools`, `offer`, `order_many`, `batch_order`, `subscribe`, `deferred_orders`, `create_deferred_order`), `client.orders` (`list`, `update`, `rotate`, `credentials`, `external_ip`, `vpn_config`, `change_protocol`, `recover`, `recovery`, `feedback`), `client.account` (`payment`, `check_balance`, `periods`, `fee`).
- Results are `TypedDict`s mirroring the OpenAPI specs; money stays a decimal string, dates ISO-8601 strings; `client.filters()` lists normalized (the server may send objects with numeric keys); `{"data": ...}` wrappers removed except for the paginated `orders.list()`.
- Errors by HTTP status: `ApiError` (`status`, `message`, `errors`, `body`) with `AuthError` (401/403), `BannedError` (456), `NotFoundError` (404), `ValidationError` (422), `RateLimitError` (429, `retry_after`); `TransportError` for network errors, timeouts and non-JSON bodies; the billing answer HTTP 200 `{"error": ...}` raises `ApiError`.
- `Accept: application/json` and `User-Agent: onlineproxy-python-api/<version>` on every request; `lang`, per-request timeout, injectable transport (`urllib` by default, zero dependencies).
- `MockOnlineProxy`: a built-in, in-process fake of the API for testing integrations offline (balance, offers, orders, cooldowns on an injected clock, `fail_next`, request log). See the [testing guide](https://on-org.github.io/onlineproxy-python-api/testing).
- Docs site, CI on Python 3.9-3.13 with ruff and mypy, packaging checks (`twine check --strict`, `check-wheel-contents`, `pyroma`) and a smoke test of the built wheel; PyPI trusted-publishing release workflow.
