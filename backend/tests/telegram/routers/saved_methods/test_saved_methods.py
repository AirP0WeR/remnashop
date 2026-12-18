from typing import Any, Optional
from unittest.mock import AsyncMock, MagicMock

from app.core.constants import USER_KEY
from app.core.enums import Locale, PaymentMethodKind, PurchaseChannel
from app.core.error_codes import ErrorCode
from app.core.exceptions import AppError, ConflictError, NotFoundError
from app.modules.saved_methods.dto import OwnSavedMethodDto, RemoveSavedMethodDto
from app.telegram.routers.saved_methods.dialog import router
from app.telegram.routers.saved_methods.getters import confirm_remove_getter, list_getter
from app.telegram.routers.saved_methods.handlers import on_card_selected, on_remove
from app.telegram.states import SavedMethods
from tests.seeded_translations import seeded_hub


def _card(
    id: int = 5,
    renews: Optional[list[int]] = None,
    kind: PaymentMethodKind = PaymentMethodKind.BANK_CARD,
    last4: Optional[str] = "4444",
) -> OwnSavedMethodDto:
    return OwnSavedMethodDto(
        id=id,
        kind=kind,
        last4=last4,
        expiry_month=8,
        expiry_year=2028,
        one_tap=True,
        auto_renew_subscription_ids=renews or [],
    )


def _manager(dialog_data: Optional[dict[str, Any]] = None) -> AsyncMock:
    manager = AsyncMock()
    manager.middleware_data = {USER_KEY: MagicMock(id=1, language=Locale.RU)}
    manager.dialog_data = dialog_data if dialog_data is not None else {}
    return manager


def _subscription(id: int, name: str) -> MagicMock:
    snapshot = MagicMock()
    snapshot.display_name.return_value = name
    return MagicMock(id=id, plan_snapshot=snapshot)


async def _list(cards: list[OwnSavedMethodDto]) -> dict[str, Any]:
    return await list_getter.__dishka_orig_func__(
        _manager(),
        list_own_saved_methods=AsyncMock(return_value=cards),
        i18n=seeded_hub(Locale.RU),
    )


async def _confirm(cards: list[OwnSavedMethodDto]) -> dict[str, Any]:
    return await confirm_remove_getter.__dishka_orig_func__(
        _manager({"saved_method_id": 5}),
        list_own_saved_methods=AsyncMock(return_value=cards),
        list_own_subscriptions=AsyncMock(
            return_value=[_subscription(1, "Старт <1>"), _subscription(2, "Про")]
        ),
        i18n=seeded_hub(Locale.RU),
    )


async def _remove(error: Optional[AppError] = None) -> tuple[AsyncMock, AsyncMock, MagicMock]:
    manager = _manager({"saved_method_id": 5})
    callback = MagicMock(answer=AsyncMock())
    use_case = AsyncMock(side_effect=error)
    await on_remove.__dishka_orig_func__(
        callback,
        MagicMock(),
        manager,
        remove_own_saved_method=use_case,
        i18n=seeded_hub(Locale.RU),
    )
    return manager, use_case, callback


def test_the_dialog_has_both_windows() -> None:
    assert set(router.windows) == {SavedMethods.LIST, SavedMethods.CONFIRM_REMOVE}


async def test_the_list_names_every_card() -> None:
    data = await _list([_card(5), _card(6)])

    assert [(m["id"], m["label"].text) for m in data["methods"]] == [
        (5, "Карта •• 4444"),
        (6, "Карта •• 4444"),
    ]


async def test_an_empty_list_says_so() -> None:
    data = await _list([])

    assert data["methods"] == []
    assert "Сохранённых карт нет" in data["window_text"]


async def test_removal_names_the_subscriptions_that_stop_renewing() -> None:
    text = (await _confirm([_card(renews=[1])]))["window_text"]

    assert text.startswith("<b>Отвязать карту •• 4444?</b>")
    assert "Карта •• 4444" not in text
    # plan names are the shop's text, not markup
    assert "Старт &lt;1&gt;" in text and "Про" not in text


async def test_removal_of_a_card_nothing_renews_from_mentions_no_renewal() -> None:
    text = (await _confirm([_card()]))["window_text"]

    assert "карту •• 4444" in text and "Автопродление" not in text


async def test_removal_of_a_method_without_digits_names_it_in_the_title() -> None:
    text = (await _confirm([_card(kind=PaymentMethodKind.SBP, last4=None)]))["window_text"]

    assert text.startswith("<b>Отвязать способ оплаты «СБП»?</b>")


async def test_a_card_removed_elsewhere_leaves_only_the_way_back() -> None:
    data = await _confirm([])

    assert data["can_remove"] is False


async def test_picking_a_card_asks_first() -> None:
    manager = _manager()
    manager.item_id = "5"

    await on_card_selected(MagicMock(), MagicMock(), manager)

    assert manager.dialog_data["saved_method_id"] == 5
    manager.switch_to.assert_awaited_once_with(SavedMethods.CONFIRM_REMOVE)


async def test_removal_returns_to_the_list() -> None:
    manager, use_case, callback = await _remove()

    use_case.assert_awaited_once_with(
        manager.middleware_data[USER_KEY],
        RemoveSavedMethodDto(method_id=5, channel=PurchaseChannel.BOT),
    )
    callback.answer.assert_awaited_once()
    manager.switch_to.assert_awaited_once_with(SavedMethods.LIST)


async def test_a_second_tap_on_remove_also_ends_in_the_list() -> None:
    manager, _, callback = await _remove(NotFoundError("x", code=ErrorCode.SAVED_METHOD_NOT_FOUND))

    callback.answer.assert_awaited_once()
    manager.switch_to.assert_awaited_once_with(SavedMethods.LIST)


async def test_a_card_being_charged_stays_and_says_so_for_longer() -> None:
    manager, _, callback = await _remove(ConflictError("x", code=ErrorCode.SAVED_METHOD_CHARGING))

    callback.answer.assert_awaited_once_with(
        "⏳ Оплата этой картой ещё обрабатывается. Отвязать карту можно после её результата.",
        important=True,
    )
    manager.switch_to.assert_awaited_once_with(SavedMethods.LIST)
