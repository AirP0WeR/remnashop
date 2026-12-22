from dataclasses import replace
from decimal import Decimal
from typing import Final, Optional

from app.core.error_codes import ErrorCode
from app.core.exceptions import ConflictError
from app.modules.account_merge.dto import (
    OAUTH_CONFLICT_PREFIX,
    MergeConflictKey,
    MergedUserDto,
    MergeLinksDto,
    MergeSide,
)
from app.modules.account_merge.rules import compute_conflicts
from app.modules.users import UserDto

# identities that can't be reconciled: the customer has to unlink one first
_IDENTITY_KEYS: Final[tuple[str, ...]] = (
    MergeConflictKey.TELEGRAM,
    MergeConflictKey.EMAIL,
    OAUTH_CONFLICT_PREFIX,
)


def ensure_customer_mergeable(current: UserDto, other: UserDto, links: MergeLinksDto) -> None:
    if current.is_review_account or other.is_review_account:
        raise ConflictError(
            "The site review account can't be merged", code=ErrorCode.REVIEW_ACCOUNT_RESTRICTED
        )
    if other.is_privileged:
        raise ConflictError(
            "Staff account can't be merged", code=ErrorCode.MERGE_ACCOUNT_PRIVILEGED
        )
    if other.is_blocked:
        raise ConflictError("Account is blocked", code=ErrorCode.MERGE_ACCOUNT_BLOCKED)
    for conflict in compute_conflicts(other, current, links):
        if conflict.key.startswith(_IDENTITY_KEYS):
            raise ConflictError(
                f"A different '{conflict.key}' is already linked",
                code=ErrorCode.MERGE_IDENTITY_CONFLICT,
            )


def customer_sides(current: UserDto, other: UserDto, links: MergeLinksDto) -> dict[str, MergeSide]:
    sides: dict[str, MergeSide] = {}
    for conflict in compute_conflicts(other, current, links):
        key = conflict.key
        if key in (MergeConflictKey.NAME, MergeConflictKey.LANGUAGE):
            sides[key] = "target"
        elif key == MergeConflictKey.PERSONAL_DISCOUNT:
            sides[key] = (
                "source" if other.personal_discount > current.personal_discount else "target"
            )
        elif key == MergeConflictKey.PURCHASE_DISCOUNT:
            sides[key] = (
                "source" if other.purchase_discount > current.purchase_discount else "target"
            )
        elif key == MergeConflictKey.MARKUP:
            # the customer never sees it, so merging can't be a way to shed it
            sides[key] = "source" if other.markup_percent > current.markup_percent else "target"
        elif key == MergeConflictKey.REFERRED_BY:
            earlier = (
                links.source_referred_at is not None
                and links.target_referred_at is not None
                and links.source_referred_at < links.target_referred_at
            )
            sides[key] = "source" if earlier else "target"
    return sides


def _has_invitee_reward(user: UserDto) -> bool:
    return user.invitee_reward_points > 0 or user.invitee_reward_days > 0


def _unearned_side(current: UserDto, other: UserDto, links: MergeLinksDto) -> Optional[UserDto]:
    # an account invited by the one it merges with was never a new customer
    if links.source_referrer_id == current.id:
        return other
    if links.target_referrer_id == other.id:
        return current
    if _has_invitee_reward(current) and _has_invitee_reward(other):
        return other
    return None


def without_repeated_invitee_reward(
    merged: MergedUserDto, current: UserDto, other: UserDto, links: MergeLinksDto
) -> MergedUserDto:
    """One person is invited once: otherwise signing up again and merging, over
    and over, farms the reward."""
    unearned = _unearned_side(current, other, links)
    if unearned is None:
        return merged
    return replace(
        merged,
        # a spent reward counts too: what it bought moves over; only the total stops at zero
        points=max(merged.points - unearned.invitee_reward_points, Decimal(0)),
        bonus_days=max(merged.bonus_days - unearned.invitee_reward_days, 0),
        invitee_reward_points=merged.invitee_reward_points - unearned.invitee_reward_points,
        invitee_reward_days=merged.invitee_reward_days - unearned.invitee_reward_days,
    )
