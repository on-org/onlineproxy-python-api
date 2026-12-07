from __future__ import annotations

import re
import socket
import urllib.error
from pathlib import Path
from typing import List

import pytest

from onlineproxy import (
    ApiError,
    AuthError,
    BannedError,
    HttpRequest,
    HttpResponse,
    NotFoundError,
    OnlineProxy,
    OnlineProxyError,
    RateLimitError,
    TransportError,
    ValidationError,
    __version__,
)

from .helpers import Reply, fake_client, fixture


class TestOptionsAndEncoding:
    def test_version_matches_pyproject(self) -> None:
        text = (Path(__file__).resolve().parent.parent / "pyproject.toml").read_text("utf-8")
        match = re.search(r'^version = "([^"]+)"', text, re.M)
        assert match and __version__ == match.group(1)

    def test_bearer_accept_user_agent_no_lang_unless_set(self) -> None:
        client, fake = fake_client(Reply(fixture("get_api_client_v1_balance_200")))
        client.client.balance()
        call = fake.last()
        assert call.headers["Authorization"] == "Bearer test-key"
        assert call.headers["Accept"] == "application/json"
        assert call.headers["User-Agent"] == f"onlineproxy-python-api/{__version__}"
        assert "Content-Type" not in call.headers
        assert call.query == []
        assert call.request.timeout == 30.0

    def test_lang_and_base_url_without_trailing_slash(self) -> None:
        client, fake = fake_client(Reply({"balance": "1.00"}), base_url="https://api.test/api", lang="ru")
        client.client.balance()
        assert fake.last().url.split("?")[0] == "https://api.test/api/client/v1/balance"
        assert fake.last().query == [("lang", "ru")]

    def test_no_authorization_without_token(self) -> None:
        client, fake = fake_client(Reply({"balance": "1.00"}), api_key=None)
        client.client.balance()
        assert "Authorization" not in fake.last().headers

    def test_default_base_url(self) -> None:
        seen: List[HttpRequest] = []

        def transport(request: HttpRequest) -> HttpResponse:
            seen.append(request)
            return HttpResponse(200, b'{"balance":"1.00"}')

        OnlineProxy("k", transport=transport).client.balance()
        assert seen[0].url == "https://onlineproxy.io/api/client/v1/balance"
        assert (seen[0].method, seen[0].body) == ("GET", None)

    def test_rejects_non_http_base_url(self) -> None:
        with pytest.raises(ValueError, match="http"):
            OnlineProxy("k", base_url="file:///etc/")

    def test_lists_with_brackets_booleans_1_0_nested_filters_empty_omitted(self) -> None:
        client, fake = fake_client(Reply({"data": []}), Reply(fixture("get_api_v1_sale_offer_200")))
        client.sale.pools({"geo_country": ["US", "DE"], "type": [], "protocol": ["http"]}, city_rotation=False)
        assert fake.calls[0].query == [
            ("geo_country[]", "US"),
            ("geo_country[]", "DE"),
            ("protocol[]", "http"),
            ("city_rotation", "0"),
        ]
        client.sale.offer(
            filters={"type": "shared", "geo_country": ["US"], "city_rotation": True}, period=7, price="1.50", count=3
        )
        assert fake.calls[1].query == [
            ("filters[geo_country][]", "US"),
            ("filters[city_rotation]", "1"),
            ("filters[type]", "shared"),
            ("period", "7"),
            ("price", "1.50"),
            ("count", "3"),
        ]

    def test_rejects_bad_path_id_and_unknown_filter_keys_before_sending(self) -> None:
        client, fake = fake_client()
        with pytest.raises(TypeError):
            client.client.proxy(1.5)  # type: ignore[arg-type]
        with pytest.raises(TypeError):
            client.orders.rotate(0)
        with pytest.raises(TypeError, match="geoCountry"):
            client.client.tariffs({"geoCountry": ["DE"]})  # type: ignore[arg-type]
        assert fake.calls == []


class TestResponseHandling:
    def test_401_auth_error_with_server_message(self) -> None:
        client, _ = fake_client(Reply(fixture("get_api_client_v1_balance_anon_401"), 401))
        with pytest.raises(AuthError) as info:
            client.client.balance()
        error = info.value
        assert isinstance(error, ApiError) and isinstance(error, OnlineProxyError)
        assert (error.status, error.message, error.errors) == (401, "Unauthenticated.", {})
        assert error.body == {"message": "Unauthenticated."}
        assert str(error) == "Unauthenticated."

    def test_403_auth_error(self) -> None:
        client, _ = fake_client(Reply({"message": "This action is unauthorized."}, 403))
        with pytest.raises(AuthError):
            client.client.proxy(1)

    def test_404_not_found(self) -> None:
        client, _ = fake_client(Reply(fixture("get_api_v1_proxy-recoveries_proxy_recovery_404"), 404))
        with pytest.raises(NotFoundError) as info:
            client.orders.recovery(9)
        assert (info.value.status, info.value.message) == (404, "ProxyRecovery not found.")

    def test_422_validation_error_with_errors(self) -> None:
        body = fixture("get_api_v1_sale_offer_422")
        client, _ = fake_client(Reply(body, 422))
        with pytest.raises(ValidationError) as info:
            client.sale.offer(filters={"type": "shared"}, period=1, price="1.00", count=1)
        assert info.value.status == 422
        assert info.value.errors == body["errors"]
        assert info.value.errors["filters.type"] == ["The filters.type field is required."]

    def test_429_retry_after_from_header_none_without(self) -> None:
        client, _ = fake_client(
            Reply(fixture("post_api_client_v1_rotate_flow_429"), 429, headers={"Retry-After": "120"}),
            Reply({"message": "The limit of 25 active subscriptions has been reached"}, 429),
        )
        with pytest.raises(RateLimitError) as info:
            client.client.rotate("t" * 64)
        assert (info.value.status, info.value.retry_after) == (429, 120)
        assert info.value.message == "Too many attempts. Try again in 120 seconds."
        with pytest.raises(RateLimitError) as info:
            client.sale.subscribe(email="a@b.c")
        assert info.value.retry_after is None

    def test_456_banned(self) -> None:
        client, _ = fake_client(Reply({"message": "Banned"}, 456))
        with pytest.raises(BannedError) as info:
            client.client.balance()
        assert isinstance(info.value, ApiError)
        assert (info.value.status, info.value.message) == (456, "Banned")

    def test_400_and_500_api_error_reason_without_message(self) -> None:
        client, _ = fake_client(Reply(fixture("get_api_client_v1_rotate_anon_400"), 400), Reply({}, 500))
        with pytest.raises(ApiError) as info:
            client.client.rotate("t" * 64)
        assert type(info.value) is ApiError
        assert (info.value.status, info.value.message) == (400, "Proxy expired or doesn't exist.")
        with pytest.raises(ApiError) as info:
            client.client.balance()
        assert (info.value.status, info.value.message) == (500, "Internal Server Error")

    def test_billing_quirk_http_200_error_is_api_error(self) -> None:
        client, _ = fake_client(Reply({"error": "Payment not found!"}), Reply({"error": "WARNING_LOW_BALANCE"}))
        with pytest.raises(ApiError) as info:
            client.sale.order_many(period=1, price="1.00")
        assert type(info.value) is ApiError
        assert (info.value.status, info.value.message, info.value.errors) == (200, "Payment not found!", {})
        assert info.value.body == {"error": "Payment not found!"}
        with pytest.raises(ApiError) as info:
            client.account.check_balance("1.00", 1)
        assert (info.value.status, info.value.message) == (200, "WARNING_LOW_BALANCE")

    def test_non_json_body_transport_error_with_excerpt(self) -> None:
        html = "<html>" + "x" * 600 + "</html>"
        client, _ = fake_client(Reply(raw=html, status=502), Reply(raw="<html>ok</html>"))
        with pytest.raises(TransportError) as info:
            client.client.balance()
        assert (info.value.status, info.value.body) == (502, html[:500])
        with pytest.raises(TransportError) as info:
            client.client.balance()
        assert info.value.status == 200

    def test_network_failure_transport_error_without_status(self) -> None:
        client, _ = fake_client(ConnectionRefusedError("refused"))
        with pytest.raises(TransportError) as info:
            client.client.balance()
        assert info.value.status is None
        assert info.value.message == "Network error: refused"
        assert isinstance(info.value.__cause__, ConnectionRefusedError)

    def test_timeout_transport_error(self) -> None:
        client, _ = fake_client(urllib.error.URLError(socket.timeout("timed out")), timeout=5)
        with pytest.raises(TransportError) as info:
            client.client.balance()
        assert (info.value.status, info.value.message) == (None, "Request timed out after 5 s")

    def test_204_no_body_parsing(self) -> None:
        client, fake = fake_client(Reply(status=204))
        assert client.client.set_fingerprint(5, None) is True
        assert fake.last().path == "client/v1/proxies/5/fingerprint"
