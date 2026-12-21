from collections.abc import Collection
from typing import Any, Final, Optional, Union

from sqlalchemy import ARRAY, BigInteger, ColumnElement, and_, any_, literal, or_, select
from sqlalchemy.orm import InstrumentedAttribute

from app.core.db.models.subscription import Subscription
from app.core.db.models.subscription_switch_off import SubscriptionSwitchOff
from app.core.db.models.user import User
from app.core.enums import Role, SubscriptionStatus

_IntColumn = Union[
    InstrumentedAttribute[int], InstrumentedAttribute[Optional[int]], ColumnElement[int]
]

# SwitchOffSource.EXPIRY, which core can't import
_EXPIRY: Final[str] = "EXPIRY"
_STAFF_ROLES: Final[tuple[Role, ...]] = tuple(role for role in Role if role is not Role.USER)


def in_ids(column: _IntColumn, ids: Collection[int]) -> ColumnElement[bool]:
    # one array bind, not IN (...): a long id list would pass asyncpg's
    # 32,767 bind-parameter cap
    return column == any_(literal(list(ids), ARRAY(BigInteger)))


def customer_rows(column: _IntColumn) -> ColumnElement[bool]:
    """Rows of a NOT NULL user id column that belong to customers. Excludes the
    few staff ids instead of matching every customer: past a few hundred thousand
    customers an `IN (customers)` under an OR stops fitting a hash and goes quadratic."""
    # `in_`, not `!= USER`: an inequality can't use ix_users_role
    return column.notin_(select(User.id).where(User.role.in_(_STAFF_ROLES)))


def visible_rows(column: _IntColumn, viewer_id: int) -> ColumnElement[bool]:
    # same rule as visible_user: staff rows are hidden, the viewer's own are not
    return or_(customer_rows(column), column == viewer_id)


def _active_switch_offs(table: type[Subscription], *conditions: Any) -> ColumnElement[bool]:
    return (
        select(SubscriptionSwitchOff.id)
        .where(
            SubscriptionSwitchOff.subscription_id == table.id,
            SubscriptionSwitchOff.lifted_at.is_(None),
            *conditions,
        )
        .exists()
    )


def active_switch_off(source: str, table: type[Subscription] = Subscription) -> ColumnElement[bool]:
    return _active_switch_offs(table, SubscriptionSwitchOff.source == source)


def disabled_by_expiry(table: type[Subscription] = Subscription) -> ColumnElement[bool]:
    """Switched off by the expiry rule alone, as `SubscriptionDto.disabled_by_expiry`."""
    return and_(
        table.status == SubscriptionStatus.DISABLED,
        active_switch_off(_EXPIRY, table),
        ~_active_switch_offs(table, SubscriptionSwitchOff.source != _EXPIRY),
    )


def expired_subscription(table: type[Subscription] = Subscription) -> ColumnElement[bool]:
    """Expired as its customer sees it: the expiry rule's switch-off is an expired subscription
    to renew, not an admin's."""
    return or_(table.status == SubscriptionStatus.EXPIRED, disabled_by_expiry(table))
