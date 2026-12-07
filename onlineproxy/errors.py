"""Exceptions raised by the SDK. Every one extends :class:`OnlineProxyError`."""

from __future__ import annotations

from typing import Any, Dict, List, Optional


class OnlineProxyError(Exception):
    """Base class of every error raised by the SDK."""


class ApiError(OnlineProxyError):
    """The API answered with an error: a non-2xx status with a JSON body, or a 2xx body that is only
    ``{"error": "..."}`` (billing errors of ``sale.order_many``, ``sale.batch_order``, ``account.check_balance``).

    Branch on the class or :attr:`status`, never on :attr:`message` (it is localized).
    """

    def __init__(
        self, status: int, message: str, errors: Optional[Dict[str, List[str]]] = None, body: Any = None
    ) -> None:
        super().__init__(message)
        self.status = status
        """HTTP status (``200`` for the billing quirk)."""
        self.message = message
        """The server's ``message``, else the HTTP reason."""
        self.errors: Dict[str, List[str]] = errors or {}
        """Field path (dot notation, e.g. ``filters.type``) -> messages; ``{}`` unless the server sent ``errors``."""
        self.body = body
        """The parsed response body."""


class AuthError(ApiError):
    """401 or 403: missing or wrong token, API access disabled, IP not allowed, or someone else's resource."""


class BannedError(ApiError):
    """456: the account is banned."""


class NotFoundError(ApiError):
    """404: the id in the path does not exist."""


class ValidationError(ApiError):
    """422: validation failed; see :attr:`errors`."""


class RateLimitError(ApiError):
    """429: rate limit or a per-proxy cooldown."""

    def __init__(
        self,
        status: int,
        message: str,
        errors: Optional[Dict[str, List[str]]] = None,
        body: Any = None,
        retry_after: Optional[int] = None,
    ) -> None:
        super().__init__(status, message, errors, body)
        self.retry_after = retry_after
        """Seconds from the ``Retry-After`` header; ``None`` when the server sent none (the subscription limit)."""


class TransportError(OnlineProxyError):
    """Network failure, request timeout, or a response that is not JSON where JSON was expected."""

    def __init__(self, message: str, status: Optional[int] = None, body: str = "") -> None:
        super().__init__(message)
        self.message = message
        self.status = status
        """HTTP status, or ``None`` when no response arrived (network error, timeout)."""
        self.body = body
        """Start of the response body (up to 500 chars), empty when none."""
