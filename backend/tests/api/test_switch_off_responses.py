from datetime import datetime, timezone
from typing import Optional

from app.core.enums import Locale
from app.modules.subscriptions.api.schemas import OwnSubscriptionResponse, SubscriptionResponse
from app.modules.subscriptions.dto import HoldReason, SwitchOffDto
from app.modules.subscriptions.events import SwitchOffSource
from tests.modules.subscriptions.factories import make_subscription_dto

_AT = datetime(2026, 12, 1, tzinfo=timezone.utc)


def _off(source: SwitchOffSource, **fields: object) -> SwitchOffDto:
    return SwitchOffDto(id=1, subscription_id=1, source=source, created_at=_AT, **fields)  # type: ignore[arg-type]


def _own(*offs: SwitchOffDto) -> OwnSubscriptionResponse:
    dto = make_subscription_dto(switch_offs=list(offs))
    return OwnSubscriptionResponse.from_dto(dto, secret="s", locale=Locale.EN)


def test_switch_off_response_lists_active_reasons() -> None:
    dto = make_subscription_dto(
        switch_offs=[
            _off(SwitchOffSource.EXPIRY),
            _off(SwitchOffSource.ADMIN, reason=HoldReason.TORRENT, notify_customer=False),
        ]
    )

    response = SubscriptionResponse.model_validate(dto, from_attributes=True)

    assert [off.source for off in response.switch_offs] == [
        SwitchOffSource.EXPIRY,
        SwitchOffSource.ADMIN,
    ]
    assert response.switch_offs[1].reason is HoldReason.TORRENT
    assert response.switch_offs[1].notify_customer is False
    assert response.expiry_disabled_at == _AT


def test_own_response_hold_only_from_admin() -> None:
    system = _own(_off(SwitchOffSource.EXPIRY), _off(SwitchOffSource.CHANNEL))
    assert not system.held
    assert (system.hold_until, system.hold_reason, system.hold_comment) == (None, None, None)
    assert system.paused_by_channel_leave

    until: Optional[datetime] = datetime(2026, 12, 20, tzinfo=timezone.utc)
    held = _own(
        _off(SwitchOffSource.ADMIN, reason=HoldReason.ABUSE, comment="see support", until=until)
    )
    assert held.held
    assert (held.hold_until, held.hold_reason, held.hold_comment) == (
        until,
        HoldReason.ABUSE,
        "see support",
    )
    assert not held.paused_by_channel_leave


def test_own_response_keeps_a_silent_pause_comment_from_the_customer() -> None:
    silent = _own(
        _off(
            SwitchOffSource.ADMIN,
            reason=HoldReason.ABUSE,
            comment="reseller?",
            notify_customer=False,
        )
    )

    assert silent.held
    assert silent.hold_comment is None
