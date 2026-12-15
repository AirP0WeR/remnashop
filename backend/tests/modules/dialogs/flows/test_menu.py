import sys

import pytest

from app.modules.dialogs import catalog


@pytest.fixture(autouse=True)
def _clean():
    catalog._reset_for_tests()
    yield
    catalog._reset_for_tests()


def test_importable_without_aiogram(monkeypatch: pytest.MonkeyPatch) -> None:
    # absent, as in the api image, not merely unused
    for name in list(sys.modules):
        if name == "aiogram" or name.startswith("aiogram."):
            monkeypatch.delitem(sys.modules, name, raising=False)
    monkeypatch.setitem(sys.modules, "aiogram", None)

    monkeypatch.delitem(sys.modules, "app.modules.dialogs.flows.menu", raising=False)
    from app.modules.dialogs.flows.menu import register_menu_metadata  # noqa: PLC0415

    register_menu_metadata()
    assert catalog.has_window("menu.main")


def test_register_menu_metadata_populates_full_catalog() -> None:
    from app.modules.dialogs.flows.menu import register_menu_metadata  # noqa: PLC0415

    register_menu_metadata()

    keys = {w.key for w in catalog.all_windows()}
    assert keys == {
        "menu.main",
        "menu.devices",
        "menu.device",
        "menu.device_rename",
        "menu.device_confirm_delete",
        "menu.device_confirm_delete_all",
        "menu.device_confirm_reissue",
    }
    assert {
        "get_trial",
        "delete_device",
        "delete_all_devices",
        "reissue_subscription",
    } <= catalog.action_keys()
    assert {
        "trial_available",
        "has_device_limit",
        "connectable",
        "has_devices",
        "is_staff",
        "is_owner",
    } <= catalog.condition_keys()
    assert "subscription_url" in catalog.variable_keys()
    # no handler bound, yet the keys are visible, as the api process needs
    assert catalog.has_action_handler("get_trial") is False


def test_register_menu_metadata_is_idempotent() -> None:
    from app.modules.dialogs.flows.menu import register_menu_metadata  # noqa: PLC0415

    register_menu_metadata()
    register_menu_metadata()
    assert len(catalog.all_windows()) == 7


def test_register_all_flow_metadata_calls_menu() -> None:
    from app.modules.dialogs.flows import register_all_flow_metadata  # noqa: PLC0415

    register_all_flow_metadata()
    assert catalog.has_window("menu.main")


def test_the_menu_connect_button_is_optional_while_the_way_to_the_card_is_not() -> None:
    from app.modules.dialogs.flows import register_all_flow_metadata  # noqa: PLC0415

    register_all_flow_metadata()
    required = {
        window.key: {button.key for button in window.buttons if button.required}
        for window in catalog.all_windows()
    }

    assert "connect" not in required["menu.main"]
    # a customer still connects from the subscription card
    assert {"subscription", "subscriptions"} <= required["menu.main"]
    assert "connect" in required["subscriptions.card"]
