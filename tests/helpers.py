"""Fake transport for the offline tests."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Tuple, Union
from urllib.parse import parse_qsl, urlsplit

from onlineproxy import HttpRequest, HttpResponse, OnlineProxy

FIXTURES = Path(__file__).parent / "fixtures"


def fixture(name: str) -> Any:
    """A capture from ``spec/captures/`` (sanitized real answers), copied to ``tests/fixtures/``."""
    return json.loads((FIXTURES / f"{name}.json").read_text("utf-8"))


@dataclass
class Reply:
    """A canned answer: a JSON value, or ``raw`` for a non-JSON body."""

    json: Any = None
    status: int = 200
    raw: Optional[Union[str, bytes]] = None
    headers: Mapping[str, str] = field(default_factory=dict)


@dataclass
class Call:
    request: HttpRequest

    @property
    def url(self) -> str:
        return self.request.url

    @property
    def path(self) -> str:
        """Path relative to the fake base ``https://api.test/api/``."""
        return urlsplit(self.request.url).path.replace("/api/", "", 1)

    @property
    def query(self) -> List[Tuple[str, str]]:
        """Query as ``(key, value)`` pairs in order (repeated keys stay)."""
        return parse_qsl(urlsplit(self.request.url).query)

    @property
    def headers(self) -> Dict[str, str]:
        return dict(self.request.headers)

    @property
    def method(self) -> str:
        return self.request.method

    @property
    def body(self) -> Any:
        return None if self.request.body is None else json.loads(self.request.body)


@dataclass
class Fake:
    """Answers ``replies`` in order and records every call."""

    replies: List[Union[Reply, BaseException]]
    calls: List[Call] = field(default_factory=list)

    def __call__(self, request: HttpRequest) -> HttpResponse:
        self.calls.append(Call(request))
        if not self.replies:
            raise AssertionError(f"unexpected request {request.url}")
        reply = self.replies.pop(0)
        if isinstance(reply, BaseException):
            raise reply
        if reply.status == 204:
            body = b""
        elif reply.raw is not None:
            body = reply.raw.encode() if isinstance(reply.raw, str) else reply.raw
        else:
            body = json.dumps(reply.json).encode()
        return HttpResponse(reply.status, body, reply.headers)

    def last(self) -> Call:
        """The only call made; fails when there were more or none."""
        assert len(self.calls) == 1, f"expected 1 request, got {len(self.calls)}"
        return self.calls[0]


def fake_client(*replies: Union[Reply, BaseException], **options: Any) -> Tuple[OnlineProxy, Fake]:
    """Client on a fake transport that answers ``replies`` in order and records every call."""
    fake = Fake(list(replies))
    kwargs: Dict[str, Any] = {"base_url": "https://api.test/api/", **options}
    kwargs.setdefault("api_key", "test-key")
    return OnlineProxy(transport=fake, **kwargs), fake
