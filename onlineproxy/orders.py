from __future__ import annotations

from typing import TYPE_CHECKING, Any, Dict, Optional, Union, cast

from ._normalize import UNSET, Unset, compact, path_id
from .models import (
    CityRotationFreq,
    Credentials,
    ExternalIp,
    Feedback,
    Order,
    OrderRotation,
    Page,
    Protocol,
    ProtocolChange,
    ProxyRecovery,
    VpnConfig,
)

if TYPE_CHECKING:
    from .client import DownloadFn, RequestFn


class OrdersApi:
    """Bought orders (``v1/orders``, ``v1/proxy-recoveries``): ``client.orders``."""

    def __init__(self, request: RequestFn, download: DownloadFn) -> None:
        self._request = request
        self._download = download

    def list(self, *, from_: Optional[str] = None, to: Optional[str] = None, page: Optional[int] = None) -> Page:
        """Your orders, newest first, 15 per page. ``from_``/``to`` filter by creation time (inclusive; sent as
        ``from``/``to``)."""
        return cast(Page, self._request("GET", "v1/orders/buyer", query={"from": from_, "to": to, "page": page}))

    def update(
        self,
        id: int,
        /,
        *,
        rotate_ip_freq: Optional[int] = None,
        rotate_city_freq: Optional[CityRotationFreq] = None,
        prolong_period: Union[int, Unset, None] = UNSET,
    ) -> Order:
        """Changes rotation intervals and auto-renewal; omitted arguments keep their values.
        ``prolong_period=None`` turns auto-renewal off."""
        body: Dict[str, Any] = compact(rotate_ip_freq=rotate_ip_freq, rotate_city_freq=rotate_city_freq)
        if prolong_period is not UNSET:
            body["prolong_period"] = prolong_period
        return cast(Order, self._request("PUT", f"v1/orders/{path_id(id)}", body=body)["data"])

    def rotate(self, id: int, /) -> OrderRotation:
        """Queues an IP rotation (once per 60 s per order). Returns the seconds until the next one is allowed."""
        return cast(OrderRotation, self._request("POST", f"v1/orders/{path_id(id)}/rotate"))

    def credentials(self, id: int, /) -> Credentials:
        """Current connection settings of an active order (10 requests per minute per user)."""
        return cast(Credentials, self._request("GET", f"v1/orders/{path_id(id)}/credentials")["data"])

    def external_ip(self, id: int, /) -> ExternalIp:
        """The IP address seen through the proxy (can take ~10 s)."""
        return cast(ExternalIp, self._request("GET", f"v1/orders/{path_id(id)}/external-ip"))

    def vpn_config(self, id: int, /) -> VpnConfig:
        """Downloads the OpenVPN configuration: ``.ovpn`` (``text/plain``) or a zip, depending on the provider."""
        return self._download(f"v1/orders/{path_id(id)}/vpn-config")

    def change_protocol(self, id: int, protocol: Protocol, /) -> ProtocolChange:
        """Switches the proxy to another protocol (at most twice per order). Apply the ``to`` values of
        ``changes``."""
        path = f"v1/orders/{path_id(id)}/protocol-change"
        return cast(ProtocolChange, self._request("POST", path, body={"protocol": protocol})["data"])

    def recover(self, id: int, /, *, replace_allowed: bool) -> ProxyRecovery:
        """Queues a recovery of a non-working private proxy. Poll it with :meth:`recovery`."""
        path = f"v1/orders/{path_id(id)}/recover"
        return cast(ProxyRecovery, self._request("POST", path, body={"replace_allowed": replace_allowed})["data"])

    def recovery(self, recovery_id: int, /) -> ProxyRecovery:
        """A recovery; poll until ``status`` is not ``None``."""
        return cast(ProxyRecovery, self._request("GET", f"v1/proxy-recoveries/{path_id(recovery_id)}")["data"])

    def feedback(self, id: int, /, *, rating: Optional[bool] = None, review: Optional[str] = None) -> Feedback:
        """Creates the order feedback, or updates it (omitted arguments keep their values)."""
        body = compact(rating=rating, review=review)
        return cast(Feedback, self._request("POST", f"v1/orders/{path_id(id)}/feedback", body=body)["data"])
