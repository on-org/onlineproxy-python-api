from __future__ import annotations

import re
import urllib.parse
from typing import TYPE_CHECKING, List, Optional, cast

from ._normalize import as_list, compact, filter_wire, path_id
from .models import (
    AvailableFilters,
    Balance,
    CityRotationFreq,
    FingerprintProfiles,
    OrderFilter,
    Proxy,
    ProxyFilter,
    Tariff,
)

if TYPE_CHECKING:
    from .client import RequestFn


class ClientApi:
    """Client API (``client/v1``): ``client.client``."""

    def __init__(self, request: RequestFn) -> None:
        self._request = request

    def balance(self) -> Balance:
        """Account balance in USD."""
        return cast(Balance, self._request("GET", "client/v1/balance"))

    def filters(self, filters: Optional[ProxyFilter] = None) -> AvailableFilters:
        """Filter values of proxies available for purchase under ``filters``. Lists are normalized to lists."""
        res = self._request("GET", "client/v1/filters", query=filter_wire(filters))
        keys = ("geo_country", "geo_region", "geo_city", "geo_operator", "type", "protocol")
        return cast(AvailableFilters, {key: as_list(res.get(key)) for key in keys})

    def tariffs(self, filters: Optional[ProxyFilter] = None) -> List[Tariff]:
        """Periods available under ``filters`` with their current minimum price. ``[]`` when nothing is available."""
        return cast(List[Tariff], self._request("GET", "client/v1/tariffs", query=filter_wire(filters)))

    def order(self, *, period: int, price: str, filters: Optional[OrderFilter] = None) -> Proxy:
        """Buys one proxy and charges the balance. ``price`` must equal the current tariff price for ``period`` and
        the same filters. Not idempotent. 400 (``ApiError``) when nothing matches, the price differs, or the balance
        is low."""
        body = compact(filters=filter_wire(filters) or None, period=period, price=price)
        return cast(Proxy, self._request("POST", "client/v1/order", body=body))

    def proxies(self, *, expired: Optional[bool] = None) -> List[Proxy]:
        """Your active proxies, or with ``expired=True`` the finished ones. No pagination, no guaranteed order."""
        return cast(List[Proxy], self._request("GET", "client/v1/proxies", query={"expired": expired}))

    def proxy(self, id: int, /) -> Proxy:
        """One proxy, in any state."""
        return cast(Proxy, self._request("GET", f"client/v1/proxies/{path_id(id)}"))

    def update_proxy(
        self, id: int, /, *, rotate_ip_freq: Optional[int] = None, rotate_city_freq: Optional[CityRotationFreq] = None
    ) -> Proxy:
        """Changes the automatic IP / city rotation frequency; ``0`` disables it. Returns the updated proxy."""
        body = compact(rotate_ip_freq=rotate_ip_freq, rotate_city_freq=rotate_city_freq)
        return cast(Proxy, self._request("PUT", f"client/v1/proxies/{path_id(id)}", body=body))

    def rotate_city(self, id: int, /) -> bool:
        """Queues a change of the proxy server within the city (once per 180 s per proxy). Returns ``True``."""
        self._request("POST", f"client/v1/proxies/{path_id(id)}/rotate-city")
        return True

    def fingerprint_profiles(self, id: int, /) -> FingerprintProfiles:
        """TCP-fingerprint profiles of a private proxy and the current one."""
        return cast(FingerprintProfiles, self._request("GET", f"client/v1/proxies/{path_id(id)}/fingerprint-profiles"))

    def set_fingerprint(self, id: int, value: Optional[str], /) -> bool:
        """Sets the TCP-fingerprint profile (one of ``fingerprint_profiles()["profiles"]``), or resets it with
        ``None``. Returns ``True``."""
        self._request("PUT", f"client/v1/proxies/{path_id(id)}/fingerprint", body={"fingerprint": value})
        return True

    def rotate(self, token_or_url: str) -> bool:
        """Queues an IP rotation by the proxy's rotation token, once per 120 s per proxy. Pass the ``token`` of
        ``rotate_ip_url`` or the whole ``rotate_ip_url``. Sends no bearer token. Returns ``True``."""
        token = token_or_url
        if re.match(r"https?://", token_or_url, re.I):
            token = urllib.parse.parse_qs(urllib.parse.urlsplit(token_or_url).query).get("token", [""])[0]
        self._request("GET", "client/v1/rotate", query={"token": token}, auth=False)
        return True
