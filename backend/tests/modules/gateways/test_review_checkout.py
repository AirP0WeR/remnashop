import pytest

from app.modules.gateways.gateway_settings import yookassa_checkout_settings

_SHOP: dict[str, str] = {"payment_mode": "single", "review_recurring": "true"}


def test_reviewer_in_cabinet_gets_recurring_without_one_tap() -> None:
    settings = yookassa_checkout_settings(
        {**_SHOP, "one_tap_enabled": "true"}, reviewer=True, in_telegram=False
    )
    assert settings["payment_mode"] == "both"
    assert settings["one_tap_enabled"] == "false"


@pytest.mark.parametrize(
    ("values", "reviewer", "in_telegram"),
    [
        (_SHOP, False, False),
        (_SHOP, True, True),
        ({**_SHOP, "review_recurring": "false"}, True, False),
        ({**_SHOP, "payment_mode": "recurring"}, True, False),
    ],
)
def test_shop_settings_stay_as_stored(
    values: dict[str, str], reviewer: bool, in_telegram: bool
) -> None:
    assert yookassa_checkout_settings(values, reviewer=reviewer, in_telegram=in_telegram) == values
