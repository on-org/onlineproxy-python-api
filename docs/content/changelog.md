---
title: Changelog
description: Release notes of onlineproxy-python-api (PyPI onlineproxy).
navigation:
  order: 6
---

The full history is in [CHANGELOG.md](https://github.com/on-org/onlineproxy-python-api/blob/main/CHANGELOG.md).

## 1.0.0

First release.

- One client, `OnlineProxy(api_key)`, with four sections: `client.client` (Client API), `client.sale`, `client.orders`, `client.account` — the whole buyer API.
- Results are `TypedDict`s that follow the OpenAPI specs; money stays a decimal string.
- Typed errors by HTTP status: `ApiError`, `AuthError`, `BannedError`, `NotFoundError`, `ValidationError`, `RateLimitError` (`retry_after`), `TransportError`.
- Zero runtime dependencies (standard library `urllib`), Python 3.9+.
- `MockOnlineProxy`, an offline fake of the API for your tests — see [Testing](/testing).
