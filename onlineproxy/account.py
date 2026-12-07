from __future__ import annotations

from typing import TYPE_CHECKING, List, cast

from .models import BalanceCheck, Balances, Fee

if TYPE_CHECKING:
    from .client import RequestFn


class AccountApi:
    """Balances and configuration (``v1/user``, ``v1/config``): ``client.account``."""

    def __init__(self, request: RequestFn) -> None:
        self._request = request

    def payment(self) -> Balances:
        """Money and bonus balances. The money amounts are JSON numbers here."""
        return cast(Balances, self._request("GET", "v1/user/payment")["data"])

    def check_balance(self, price: str, count: int) -> BalanceCheck:
        """Whether the balances cover ``count`` proxies at ``price`` each, and how the payment would be split."""
        path = "v1/user/payment/check-balance"
        return cast(BalanceCheck, self._request("GET", path, query={"price": price, "count": count})["data"])

    def periods(self) -> List[int]:
        """Rental periods, days (deprecated by the server; prefer ``sale.pools``)."""
        return cast(List[int], self._request("GET", "v1/config/periods")["data"])

    def fee(self) -> Fee:
        """Service fee included in catalog prices."""
        return cast(Fee, self._request("GET", "v1/config/fee")["data"])
