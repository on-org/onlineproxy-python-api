"""``client.account`` through a fake transport with the captures as answers."""

from __future__ import annotations

import pytest

from onlineproxy import ValidationError

from .helpers import Reply, fake_client, fixture


def test_payment_amounts_are_numbers_bonus_may_be_none() -> None:
    client, fake = fake_client(Reply(fixture("get_api_v1_user_payment_200")))
    balances = client.account.payment()
    payment = balances["payment"]
    assert payment is not None
    assert (payment["balance"], payment["spent"], payment["income_usd"]) == (97.5, 2.5, 0)
    assert balances["bonus"] is None
    assert fake.last().path == "v1/user/payment"


def test_check_balance_price_and_count() -> None:
    client, fake = fake_client(
        Reply(fixture("get_api_v1_user_payment_check-balance_200")),
        Reply(fixture("get_api_v1_user_payment_check-balance_422"), 422),
    )
    check = client.account.check_balance("1.00", 1)
    assert (check["enough"], check["lack"], check["balance_left"]) == (True, "0.00", "96.50")
    assert fake.calls[0].path == "v1/user/payment/check-balance"
    assert fake.calls[0].query == [("price", "1.00"), ("count", "1")]
    with pytest.raises(ValidationError) as info:
        client.account.check_balance("", 0)
    assert info.value.errors["count"] == ["The count field is required."]


def test_periods_unwrapped() -> None:
    client, fake = fake_client(Reply(fixture("get_api_v1_config_periods_200")))
    assert client.account.periods() == [1, 7, 14]
    assert fake.last().path == "v1/config/periods"


def test_fee_percent_number_min_string() -> None:
    client, fake = fake_client(Reply(fixture("get_api_v1_config_fee_200")))
    assert client.account.fee() == {"percent": 30, "min": "0.30"}
    assert fake.last().path == "v1/config/fee"
