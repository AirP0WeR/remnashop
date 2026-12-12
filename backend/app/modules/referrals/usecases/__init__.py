from app.modules.referrals.usecases.adjust_user_bonus_days import AdjustUserBonusDaysUseCase
from app.modules.referrals.usecases.adjust_user_points import AdjustUserPointsUseCase
from app.modules.referrals.usecases.assign_referral_rewards import AssignReferralRewardsUseCase
from app.modules.referrals.usecases.attach_invited_user import AttachInvitedUserUseCase
from app.modules.referrals.usecases.attach_referral_on_registration import (
    AttachReferralOnRegistrationUseCase,
)
from app.modules.referrals.usecases.create_own_referral_invite import (
    CreateOwnReferralInviteUseCase,
)
from app.modules.referrals.usecases.detach_invited_user import DetachInvitedUserUseCase
from app.modules.referrals.usecases.get_own_referral_stats import GetOwnReferralStatsUseCase
from app.modules.referrals.usecases.get_referral_settings import GetReferralSettingsUseCase
from app.modules.referrals.usecases.get_referral_summary import GetReferralSummaryUseCase
from app.modules.referrals.usecases.get_user_referral_revenue import GetUserReferralRevenueUseCase
from app.modules.referrals.usecases.get_user_referral_stats import GetUserReferralStatsUseCase
from app.modules.referrals.usecases.is_dead_referral_link import IsDeadReferralLinkUseCase
from app.modules.referrals.usecases.list_bonus_days_targets import ListBonusDaysTargetsUseCase
from app.modules.referrals.usecases.list_invited_users import ListInvitedUsersUseCase
from app.modules.referrals.usecases.list_own_invited_users import ListOwnInvitedUsersUseCase
from app.modules.referrals.usecases.list_own_referral_invites import ListOwnReferralInvitesUseCase
from app.modules.referrals.usecases.list_referrals import ListReferralsUseCase
from app.modules.referrals.usecases.list_user_referral_rewards import (
    ListUserReferralRewardsUseCase,
)
from app.modules.referrals.usecases.preview_attach_invited_user import (
    PreviewAttachInvitedUserUseCase,
)
from app.modules.referrals.usecases.preview_detach_invited_user import (
    PreviewDetachInvitedUserUseCase,
)
from app.modules.referrals.usecases.prune_referral_invites import PruneReferralInvitesUseCase
from app.modules.referrals.usecases.redeem_bonus_days import RedeemBonusDaysUseCase
from app.modules.referrals.usecases.reset_own_referral_code import ResetOwnReferralCodeUseCase
from app.modules.referrals.usecases.reset_referral_code import ResetReferralCodeUseCase
from app.modules.referrals.usecases.reset_referral_settings import ResetReferralSettingsUseCase
from app.modules.referrals.usecases.resume_bonus_renewal import ResumeBonusRenewalUseCase
from app.modules.referrals.usecases.reverse_referral_rewards import ReverseReferralRewardsUseCase
from app.modules.referrals.usecases.update_referral_settings import UpdateReferralSettingsUseCase

__all__ = [
    "AdjustUserBonusDaysUseCase",
    "AdjustUserPointsUseCase",
    "AssignReferralRewardsUseCase",
    "AttachInvitedUserUseCase",
    "AttachReferralOnRegistrationUseCase",
    "CreateOwnReferralInviteUseCase",
    "DetachInvitedUserUseCase",
    "GetOwnReferralStatsUseCase",
    "GetReferralSettingsUseCase",
    "GetReferralSummaryUseCase",
    "GetUserReferralRevenueUseCase",
    "GetUserReferralStatsUseCase",
    "IsDeadReferralLinkUseCase",
    "ListBonusDaysTargetsUseCase",
    "ListInvitedUsersUseCase",
    "ListOwnInvitedUsersUseCase",
    "ListOwnReferralInvitesUseCase",
    "ListReferralsUseCase",
    "ListUserReferralRewardsUseCase",
    "PreviewAttachInvitedUserUseCase",
    "PreviewDetachInvitedUserUseCase",
    "PruneReferralInvitesUseCase",
    "RedeemBonusDaysUseCase",
    "ResetOwnReferralCodeUseCase",
    "ResetReferralCodeUseCase",
    "ResetReferralSettingsUseCase",
    "ResumeBonusRenewalUseCase",
    "ReverseReferralRewardsUseCase",
    "UpdateReferralSettingsUseCase",
]
