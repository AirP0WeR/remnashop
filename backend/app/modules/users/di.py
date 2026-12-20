from typing import cast

from dishka import Provider, Scope, provide, provide_all

from app.modules.blacklist import ReconcileBlacklistDispatch
from app.modules.users.blacklist_repository import UserBlacklistRepository
from app.modules.users.bulk_authority import BulkAuthority
from app.modules.users.dispatch import UserBulkLaneDispatch
from app.modules.users.repository import UserRepository
from app.modules.users.stats_repository import UserStatsRepository
from app.modules.users.tasks import reconcile_blacklist_task, run_user_bulk_lane_task
from app.modules.users.usecases import (
    BindTelegramIdUseCase,
    BlockBlacklistMatchesUseCase,
    BlockUserUseCase,
    ClearEmailUndeliverableUseCase,
    CreateAdminUseCase,
    DeleteAdminUseCase,
    DeleteUserUseCase,
    DemoteAdminUseCase,
    FindTelegramUserUseCase,
    GetAdminUseCase,
    GetCurrentUserUseCase,
    GetUserBulkJobUseCase,
    GetUserListStatsUseCase,
    GetUserRegistrationUseCase,
    GetUserUseCase,
    ListAdminsUseCase,
    ListBlacklistMatchesUseCase,
    ListUsersUseCase,
    PromoteToAdminUseCase,
    RegisterCabinetUserUseCase,
    RegisterTelegramUserUseCase,
    ResetBotMenuUseCase,
    RunUserBulkLaneUseCase,
    SetBotBlockedUseCase,
    SetMarketingOptOutUseCase,
    SetUserDiscountUseCase,
    SetUserMarkupUseCase,
    SetUserTrialAvailabilityUseCase,
    StartUserBulkBlockUseCase,
    StartUserBulkDeleteUseCase,
    StartUserBulkUnblockUseCase,
    UnbindTelegramIdUseCase,
    UnblockBlacklistMatchesUseCase,
    UnblockUserUseCase,
    UnsubscribeMarketingUseCase,
    UpdateAdminUseCase,
    UpdateOwnProfileUseCase,
    UpdateOwnSecuritySettingsUseCase,
)


class UsersProvider(Provider):
    scope = Scope.REQUEST

    repositories = provide_all(
        UserRepository,
        UserStatsRepository,
        UserBlacklistRepository,
    )
    bulk_authority = provide(BulkAuthority)
    use_cases = provide_all(
        GetCurrentUserUseCase,
        ListAdminsUseCase,
        GetAdminUseCase,
        ListUsersUseCase,
        GetUserUseCase,
        GetUserRegistrationUseCase,
        GetUserListStatsUseCase,
        ListBlacklistMatchesUseCase,
        CreateAdminUseCase,
        PromoteToAdminUseCase,
        UpdateAdminUseCase,
        DemoteAdminUseCase,
        DeleteAdminUseCase,
        DeleteUserUseCase,
        UpdateOwnProfileUseCase,
        UpdateOwnSecuritySettingsUseCase,
        RegisterTelegramUserUseCase,
        FindTelegramUserUseCase,
        RegisterCabinetUserUseCase,
        SetBotBlockedUseCase,
        SetMarketingOptOutUseCase,
        SetUserDiscountUseCase,
        SetUserMarkupUseCase,
        SetUserTrialAvailabilityUseCase,
        BindTelegramIdUseCase,
        UnbindTelegramIdUseCase,
        BlockUserUseCase,
        UnblockUserUseCase,
        ClearEmailUndeliverableUseCase,
        ResetBotMenuUseCase,
        UnsubscribeMarketingUseCase,
        UnblockBlacklistMatchesUseCase,
        BlockBlacklistMatchesUseCase,
        StartUserBulkDeleteUseCase,
        StartUserBulkBlockUseCase,
        StartUserBulkUnblockUseCase,
        RunUserBulkLaneUseCase,
        GetUserBulkJobUseCase,
    )

    @provide(scope=Scope.APP)
    def reconcile_blacklist_dispatch(self) -> ReconcileBlacklistDispatch:
        return cast(ReconcileBlacklistDispatch, reconcile_blacklist_task)

    @provide(scope=Scope.APP)
    def user_bulk_lane_dispatch(self) -> UserBulkLaneDispatch:
        return cast(UserBulkLaneDispatch, run_user_bulk_lane_task)


def get_users_providers() -> list[Provider]:
    return [UsersProvider()]
