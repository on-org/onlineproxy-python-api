from __future__ import annotations

from typing import TYPE_CHECKING, Any, Dict, List, Mapping, Optional, cast

from ._normalize import compact, filter_wire
from .models import (
    BatchOrder,
    CatalogItem,
    DeferredOrder,
    DeferredOrderStatus,
    Offer,
    OfferFilter,
    Order,
    OrderFilter,
    Period,
    Pool,
    ProxyFilter,
    Subscription,
)

if TYPE_CHECKING:
    from .client import RequestFn


def _body_filters(filters: Optional[Mapping[str, Any]]) -> Optional[Dict[str, Any]]:
    """``filters`` for a JSON body: ``None`` (omitted) when empty."""
    return filter_wire(filters) or None


class SaleApi:
    """Catalog and purchases (``v1/sale``, ``v1/deferred-orders``): ``client.sale``."""

    def __init__(self, request: RequestFn) -> None:
        self._request = request

    def catalog(self) -> List[CatalogItem]:
        """Public price overview per country (no token needed)."""
        return cast(List[CatalogItem], self._request("GET", "v1/sale/catalog", auth=False))

    def countries(self) -> List[str]:
        """Country codes enabled for the catalog, sorted (no token needed). Not a list of countries in stock."""
        return cast(List[str], self._request("GET", "v1/sale/countries", auth=False)["data"])

    def pools(
        self,
        filters: Optional[ProxyFilter] = None,
        *,
        period: Optional[Period] = None,
        city_rotation: Optional[bool] = None,
    ) -> List[Pool]:
        """Sale pools: one item per period, country, type and price, with the stock at that price."""
        query = {**filter_wire(filters), "period": period, "city_rotation": city_rotation}
        return cast(List[Pool], self._request("GET", "v1/sale/pools", query=query)["data"])

    def offer(self, *, filters: OfferFilter, period: Period, price: str, count: int) -> Offer:
        """What ``count`` purchases of the pool (``filters["type"]``, ``period``, ``price``) would get."""
        rest = {k: v for k, v in filters.items() if k != "type"}
        nested = {**filter_wire(rest), "type": filters.get("type")}
        query = {"filters": nested, "period": period, "price": price, "count": count}
        return cast(Offer, self._request("GET", "v1/sale/offer", query=query))

    def order_many(
        self,
        *,
        period: Period,
        price: str,
        filters: Optional[OrderFilter] = None,
        proxy_id: Optional[int] = None,
        referrer_shop_id: Optional[str] = None,
    ) -> Order:
        """Buys one proxy from the pool with this ``period`` and ``price`` (bonus balance first, then money).
        Showcase purchase: ``proxy_id`` with ``referrer_shop_id``. 400 ``Insufficient funds.`` /
        ``No proxies available to order``."""
        body = compact(
            filters=_body_filters(filters),
            period=period,
            price=price,
            proxy_id=proxy_id,
            referrer_shop_id=referrer_shop_id,
        )
        return cast(Order, self._request("POST", "v1/sale/order", body=body)["data"])

    def batch_order(
        self, *, period: Period, price: str, count: int, filters: Optional[OrderFilter] = None
    ) -> BatchOrder:
        """Queues the purchase of ``count`` (2-10) proxies from one pool; bought by a background job."""
        body = compact(filters=_body_filters(filters), period=period, price=price, count=count)
        return cast(BatchOrder, self._request("POST", "v1/sale/batchOrder", body=body)["data"])

    def subscribe(
        self, *, email: str, filters: Optional[OrderFilter] = None, period: Optional[Period] = None
    ) -> Subscription:
        """E-mail notification once matching proxies are in stock. An identical open subscription is returned as
        is."""
        body = compact(filters=_body_filters(filters), period=period, email=email)
        return cast(Subscription, self._request("POST", "v1/sale/order/subscriptions", body=body)["data"])

    def deferred_orders(
        self, *, status: Optional[DeferredOrderStatus] = None, recent: Optional[bool] = None
    ) -> List[DeferredOrder]:
        """Your deferred orders (not paginated). ``recent=True``: only those updated within the last 30 minutes."""
        query = {"status": status, "recent": recent}
        return cast(List[DeferredOrder], self._request("GET", "v1/deferred-orders", query=query)["data"])

    def create_deferred_order(
        self,
        *,
        period: Period,
        price: str,
        filters: Optional[OrderFilter] = None,
        proxy_id: Optional[int] = None,
        referrer_shop_id: Optional[str] = None,
    ) -> DeferredOrder:
        """Saves a purchase to run after a balance top-up that references it. No debit now."""
        body = compact(
            filters=_body_filters(filters),
            period=period,
            price=price,
            proxy_id=proxy_id,
            referrer_shop_id=referrer_shop_id,
        )
        return cast(DeferredOrder, self._request("POST", "v1/deferred-orders", body=body)["data"])
