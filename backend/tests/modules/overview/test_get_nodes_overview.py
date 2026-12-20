from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any, Optional, cast

import httpx
import pytest
from pydantic import ValidationError
from remnapy import RemnawaveSDK
from remnapy.models import NodeResponseDto

from app.core.db.uow import UnitOfWork
from app.core.enums import Locale, Role
from app.core.events import EventCategory
from app.core.exceptions import PermissionDeniedError, RemnawavePanelUnavailableError
from app.modules.event_log import EventLogRepository
from app.modules.event_log.dto import EventLogEntryDto
from app.modules.overview.usecases import GetNodesOverviewUseCase
from app.modules.users.dto import UserDto

OWNER = UserDto(id=1, login="owner", name="owner", role=Role.OWNER, language=Locale.EN)


class _NodesStub:
    def __init__(self, nodes: list[NodeResponseDto], error: Optional[Exception] = None) -> None:
        self._nodes, self._error = nodes, error

    async def get_all_nodes(self) -> list[NodeResponseDto]:
        if self._error is not None:
            raise self._error
        return self._nodes


class _SystemStub:
    def __init__(self, *, webhook: bool = True, error: Optional[Exception] = None) -> None:
        self._webhook, self._error = webhook, error

    async def get_configuration(self) -> SimpleNamespace:
        if self._error is not None:
            raise self._error
        return SimpleNamespace(notifications=SimpleNamespace(webhook=self._webhook))


def _sdk(stub: _NodesStub, system: Optional[_SystemStub] = None) -> RemnawaveSDK:
    return cast(RemnawaveSDK, SimpleNamespace(nodes=stub, system=system or _SystemStub()))


def _node(
    name: str, country: str, *, connected: bool = True, online: Optional[int] = 0, **extra: Any
) -> NodeResponseDto:
    return NodeResponseDto.model_validate(
        {
            "uuid": "00000000-0000-0000-0000-000000000001",
            "id": 1,
            "name": name,
            "address": "1.1.1.1",
            "isConnected": connected,
            "isDisabled": False,
            "isConnecting": False,
            "isTrafficTrackingActive": False,
            "viewPosition": 1,
            "countryCode": country,
            "consumptionMultiplier": 1,
            "createdAt": "2026-01-01T00:00:00Z",
            "updatedAt": "2026-01-01T00:00:00Z",
            "configProfile": {"activeConfigProfileUuid": None, "activeInbounds": []},
            "usersOnline": online,
            **extra,
        }
    )


async def test_groups_nodes_by_country_and_orders_cards(
    event_log_repository: EventLogRepository, uow: UnitOfWork
) -> None:
    sdk = _sdk(
        _NodesStub(
            [
                _node("de-b", "DE", connected=False, online=0),
                _node("nl-a", "NL", online=5),
                _node("de-a", "DE", online=9, trafficUsedBytes=1024.0),
            ]
        )
    )

    result = await GetNodesOverviewUseCase(sdk, event_log_repository, uow)(OWNER)

    assert result.available is True
    assert [n.name for n in result.nodes] == ["de-a", "nl-a", "de-b"]
    assert result.nodes[0].traffic_used_bytes == 1024
    assert [c.country_code for c in result.countries] == ["DE", "NL"]
    assert (result.countries[0].nodes, result.countries[0].connected) == (2, 1)
    assert result.countries[0].users_online == 9


async def test_missing_users_online_counts_as_zero(
    event_log_repository: EventLogRepository, uow: UnitOfWork
) -> None:
    result = await GetNodesOverviewUseCase(
        _sdk(_NodesStub([_node("a", "DE", online=None)])), event_log_repository, uow
    )(OWNER)

    assert result.nodes[0].users_online == 0


async def test_unavailable_panel_is_reported_not_raised(
    event_log_repository: EventLogRepository, uow: UnitOfWork
) -> None:
    sdk = _sdk(_NodesStub([], RemnawavePanelUnavailableError("down")))

    result = await GetNodesOverviewUseCase(sdk, event_log_repository, uow)(OWNER)

    assert result.available is False
    assert result.nodes == [] and result.countries == []


async def test_requires_the_nodes_permission(
    event_log_repository: EventLogRepository, uow: UnitOfWork
) -> None:
    actor = OWNER.model_copy(update={"permission_revokes": ["REMNAWAVE_NODES_VIEW"]})

    with pytest.raises(PermissionDeniedError):
        await GetNodesOverviewUseCase(_sdk(_NodesStub([])), event_log_repository, uow)(actor)


async def test_unparsable_panel_response_is_reported_not_raised(
    event_log_repository: EventLogRepository, uow: UnitOfWork
) -> None:
    sdk = _sdk(_NodesStub([], ValidationError.from_exception_data("X", [])))

    result = await GetNodesOverviewUseCase(sdk, event_log_repository, uow)(OWNER)

    assert result.available is False


async def test_transport_error_before_the_breaker_opens_marks_the_card_unavailable(
    event_log_repository: EventLogRepository, uow: UnitOfWork
) -> None:
    sdk = _sdk(_NodesStub([], httpx.ConnectError("down")))

    result = await GetNodesOverviewUseCase(sdk, event_log_repository, uow)(OWNER)

    assert result.available is False


async def _node_event(
    repository: EventLogRepository, event_type: str, node: str, at: datetime
) -> None:
    await repository.create(
        EventLogEntryDto(
            category=EventCategory.INFRASTRUCTURE,
            event_type=event_type,
            occurred_at=at,
            payload={"node_name": node},
        )
    )


async def test_offline_since_comes_from_the_last_connection_lost_event(
    event_log_repository: EventLogRepository, uow: UnitOfWork
) -> None:
    now = datetime.now(timezone.utc)
    lost, restored = "NodeConnectionLostEvent", "NodeConnectionRestoredEvent"
    await _node_event(event_log_repository, lost, "down", now - timedelta(hours=5))
    await _node_event(event_log_repository, restored, "down", now - timedelta(hours=4))
    await _node_event(event_log_repository, lost, "down", now - timedelta(hours=2))
    # restored after its last loss: that loss was a past outage
    await _node_event(event_log_repository, lost, "missed", now - timedelta(hours=3))
    await _node_event(event_log_repository, restored, "missed", now - timedelta(hours=1))
    await _node_event(event_log_repository, lost, "up", now - timedelta(hours=1))
    sdk = _sdk(
        _NodesStub(
            [
                _node("down", "DE", connected=False, lastStatusChange=now.isoformat()),
                _node("missed", "DE", connected=False),
                _node("never", "DE", connected=False),
                _node("up", "NL"),
            ]
        )
    )

    result = await GetNodesOverviewUseCase(sdk, event_log_repository, uow)(OWNER)

    since = {n.name: n.offline_since for n in result.nodes}
    assert since == {
        "down": now - timedelta(hours=2),
        "missed": None,
        "never": None,
        "up": None,
    }
