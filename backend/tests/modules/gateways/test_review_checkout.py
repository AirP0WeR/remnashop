import pytest

from app.modules.gateways.gateway_settings import yookassa_checkout_settings

_SINGLE: dict[str, str] = {"payment_mode": "single"}


def test_reviewer_in_cabinet_gets_recurring_without_one_tap() -> None:
    settings = yookassa_checkout_settings(
        {**_SINGLE, "one_tap_enabled": "true"}, review_recurring=True, in_telegram=False
    )
    assert settings["payment_mode"] == "both"
    assert settings["one_tap_enabled"] == "false"


@pytest.mark.parametrize(
    ("values", "review_recurring", "in_telegram"),
    [
        (_SINGLE, False, False),
        (_SINGLE, True, True),
        ({"payment_mode": "recurring"}, True, False),
    ],
)
def test_shop_settings_stay_as_stored(
    values: dict[str, str], review_recurring: bool, in_telegram: bool
) -> None:
    result = yookassa_checkout_settings(
        values, review_recurring=review_recurring, in_telegram=in_telegram
    )
    assert result == values
