import dataclasses
import importlib
from collections.abc import Iterator
from pathlib import Path
from typing import Any, Final, Optional, get_type_hints

import pytest

import app.modules
from app.core.actor import Actor, SyntheticActor
from app.core.enums import Role
from app.core.events import (
    MASKED,
    PERSONAL_FIELDS,
    SNAPSHOT_KEYS,
    ActorTargetEvent,
    BaseEvent,
    UserEvent,
    visible_payload,
)

# fields of events about a person that say nothing private about them
_IMPERSONAL_FIELDS: Final[frozenset[str]] = frozenset(
    """
    action ad_link_code added_days addon_id addon_type amount block_duration_s blocked_until
    changed_fields choices code comment currency days delta disable_at duration_days excluded
    expired extended_until gateway_type grace_until hours invitee_rewarded ip_address is_trial
    is_trial_available kept_session_id kind level lifted_by method minutes new_percent node_name
    notify_customer occurred_at old_percent opted_out order_id past_payments_rewarded payment_key
    percent permission_grants permission_revokes plan_id previous_plan_snapshot previous_reason
    previous_referrer_id previous_status previous_subscription_id promocode_id provider
    purchase_type reason referral_code referrer_id replaced_order_id restored return_days
    reward_type rewarded rewards_reversed rollback_subscription session_id source subscription_id
    subscription_ids traffic_limit_mb until
    """.split()
)


def _reader(role: Role = Role.ADMIN, user_id: int = 100) -> SyntheticActor:
    return SyntheticActor(id=user_id, role=role, name="r", is_privileged=True, log="[r]")


def _person(role: Role, user_id: int = 1) -> dict[str, Any]:
    return {
        "id": user_id,
        "login": "l",
        "name": "n",
        "role": role.name,
        "telegram_id": 42,
        "username": "u",
        "email": "e@x.io",
    }


def _device(role: Role, user_id: int = 1, key: str = "user") -> dict[str, Any]:
    return {key: _person(role, user_id), "hwid": "h", "platform": None, "subscription_id": 7}


@pytest.mark.parametrize("role", [Role.ADMIN, Role.OWNER])
@pytest.mark.parametrize("key", ["user", "target"])
def test_a_colleague_is_named_without_contacts_or_devices(role: Role, key: str) -> None:
    shown = visible_payload(_reader(), _device(role, key=key), {})

    assert shown == {
        key: {"id": 1, "login": "l", "name": "n", "role": role.name},
        "hwid": MASKED,
        "platform": None,
        "subscription_id": 7,
    }


@pytest.mark.parametrize(
    ("reader", "payload"),
    [
        (_reader(Role.OWNER), _device(Role.ADMIN)),
        (_reader(user_id=1), _device(Role.ADMIN, user_id=1)),
        (_reader(), _device(Role.USER)),
    ],
    ids=["owner", "own event", "customer"],
)
def test_payload_stays_whole(reader: SyntheticActor, payload: dict[str, Any]) -> None:
    assert visible_payload(reader, payload, {}) == payload


def test_a_customer_promoted_since_is_a_colleague() -> None:
    shown = visible_payload(_reader(), _device(Role.USER), {1: Role.ADMIN})

    assert shown["hwid"] == MASKED
    assert "email" not in shown["user"]


def test_a_colleague_acting_on_a_customer_hides_only_their_own_contacts() -> None:
    payload = {
        "actor": _person(Role.ADMIN),
        "target": _person(Role.USER, 2),
        "previous_telegram_id": 5,
    }

    shown = visible_payload(_reader(), payload, {})

    assert "email" not in shown["actor"]
    assert shown["target"] == payload["target"]
    assert shown["previous_telegram_id"] == 5


@pytest.mark.parametrize(
    ("source_role", "target_role"), [(Role.USER, Role.ADMIN), (Role.ADMIN, Role.USER)]
)
def test_a_merge_with_a_colleague_hides_both_accounts(source_role: Role, target_role: Role) -> None:
    payload = {"source": _person(source_role, 1), "target": _person(target_role, 2)}

    shown = visible_payload(_reader(), payload, {})

    assert "email" not in shown["source"]
    assert "email" not in shown["target"]


def test_a_source_that_is_not_a_person_stays() -> None:
    payload = {"target": _person(Role.ADMIN), "source": "BLACKLIST"}
    assert visible_payload(_reader(), payload, {})["source"] == "BLACKLIST"


def test_the_stored_payload_is_not_changed() -> None:
    payload = _device(Role.ADMIN)
    visible_payload(_reader(), payload, {})
    assert payload == _device(Role.ADMIN)


def _subclasses(event_type: type[BaseEvent]) -> Iterator[type[BaseEvent]]:
    for child in event_type.__subclasses__():
        yield child
        yield from _subclasses(child)


def _module_events() -> list[type[BaseEvent]]:
    for path in Path(app.modules.__path__[0]).glob("*/events.py"):
        importlib.import_module(f"app.modules.{path.parent.name}.events")
    return [e for e in _subclasses(BaseEvent) if e.__module__.startswith("app.modules.")]


def test_every_field_of_an_event_about_a_person_is_sorted() -> None:
    fields = {
        field.name
        for event in _module_events()
        if issubclass(event, (UserEvent, ActorTargetEvent))
        for field in dataclasses.fields(event)
    }
    # a new field goes to PERSONAL_FIELDS when it tells about the person: a contact, a device
    assert fields - SNAPSHOT_KEYS - PERSONAL_FIELDS - _IMPERSONAL_FIELDS == set()
    assert PERSONAL_FIELDS <= fields


def test_every_person_in_an_event_is_a_known_snapshot() -> None:
    keys = {
        name
        for event in _module_events()
        for name, hint in get_type_hints(event).items()
        if hint in (Actor, Optional[Actor])
    }
    assert keys <= SNAPSHOT_KEYS
