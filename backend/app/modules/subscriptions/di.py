from typing import cast

from dishka import Provider, Scope, alias, provide, provide_all

from app.modules.subscriptions.change_credit import ChangeCreditCalculator
from app.modules.subscriptions.credit_segment_repository import CreditSegmentRepository
from app.modules.subscriptions.device_name_repository import DeviceNameRepository
from app.modules.subscriptions.dispatch import (
    GrantAddOnDispatch,
    PanelSyncDispatch,
    ProcessRemnawaveWebhookDispatch,
    PurchaseSubscriptionDispatch,
    SubscriptionBulkLaneDispatch,
)
from app.modules.subscriptions.eligibility import PurchaseEligibility
from app.modules.subscriptions.idempotency_repository import PurchaseIdempotencyRepository
from app.modules.subscriptions.lifecycle import SubscriptionLifecycleService
from app.modules.subscriptions.panel_squads import PanelSquadCatalog
from app.modules.subscriptions.repository import SubscriptionRepository
from app.modules.subscriptions.revoker import PanelSubscriptionRevoker
from app.modules.subscriptions.rollback import PurchaseRollbackService
from app.modules.subscriptions.stats_repository import SubscriptionStatsRepository
from app.modules.subscriptions.switch_offs import SwitchOffService
from app.modules.subscriptions.tasks import (
    grant_addon_task,
    process_remnawave_webhook_task,
    purchase_subscription_task,
    run_panel_sync_task,
    run_subscription_bulk_lane_task,
)
from app.modules.subscriptions.trial_captcha import TrialCaptcha
from app.modules.subscriptions.trial_revocation import TrialRevocationService
from app.modules.subscriptions.usage import PanelTrafficUsage
from app.modules.subscriptions.usecases import (
    ActivateTrialSubscriptionUseCase,
    AdminDeleteAllDevicesUseCase,
    AdminDeleteDeviceUseCase,
    AdminListDevicesUseCase,
    AdminReissueSubscriptionUseCase,
    ApplyBlacklistSubscriptionActionUseCase,
    ApplyChannelMembershipUseCase,
    ChangeSubscriptionPlanUseCase,
    DeleteAllDevicesUseCase,
    DeleteDeviceUseCase,
    DeleteSubscriptionUseCase,
    DeleteUserSubscriptionsUseCase,
    DisableExpiredSubscriptionUseCase,
    EndGraceUseCase,
    EnterGraceUseCase,
    ExtendSubscriptionUseCase,
    FulfillPurchaseUseCase,
    GetAvailableTrialUseCase,
    GetPanelSyncStatusUseCase,
    GetSubscriptionBulkJobUseCase,
    GetSubscriptionListStatsUseCase,
    GetSubscriptionPanelDiffUseCase,
    GetSubscriptionUseCase,
    GetTrafficResetAnchorUseCase,
    GetUserPanelCandidatesUseCase,
    GrantAddOnUseCase,
    GrantSubscriptionUseCase,
    HandleRemnawaveWebhookUseCase,
    LiftBlacklistSwitchOffsUseCase,
    LiftSubscriptionHoldUseCase,
    LinkPanelUserUseCase,
    ListActivePlansUseCase,
    ListDevicesUseCase,
    ListMissingPanelSquadsUseCase,
    ListOwnActiveSubscriptionsUseCase,
    ListOwnSubscriptionsUsageUseCase,
    ListOwnSubscriptionsUseCase,
    ListPanelSquadsUseCase,
    ListSubscriptionsUseCase,
    LookupPanelUserUseCase,
    PlaceSilentHoldUseCase,
    PlaceSubscriptionHoldUseCase,
    ProcessRemnawaveWebhookUseCase,
    PruneIdempotencyKeysUseCase,
    PublishPanelEventUseCase,
    PullSubscriptionFromPanelUseCase,
    PurchaseSubscriptionUseCase,
    PushSubscriptionToPanelUseCase,
    ReissueSubscriptionUseCase,
    RenameDeviceUseCase,
    ResetSubscriptionTrafficUseCase,
    RestoreDuePanelConfigsUseCase,
    RevokeBlockedTrialUseCase,
    RunSubscriptionBulkLaneUseCase,
    SetSubscriptionEnabledUseCase,
    StartPanelSyncFromUseCase,
    StartPanelSyncToUseCase,
    StartSubscriptionBulkDeleteUseCase,
    StartSubscriptionBulkExtendUseCase,
    SweepExpiryDisableUseCase,
    SweepGraceUseCase,
    SweepSubscriptionHoldsUseCase,
    SyncAllFromPanelUseCase,
    SyncAllToPanelUseCase,
    SyncSubscriptionStatusUseCase,
    UpdateSubscriptionUseCase,
    WarnOfExpiryDisableUseCase,
)
from app.modules.users import SubscriptionRevoker


class SubscriptionsProvider(Provider):
    scope = Scope.REQUEST

    services = provide_all(
        SubscriptionRepository,
        CreditSegmentRepository,
        DeviceNameRepository,
        SubscriptionStatsRepository,
        PurchaseIdempotencyRepository,
        SubscriptionLifecycleService,
        SwitchOffService,
        PurchaseEligibility,
        ChangeCreditCalculator,
        PanelSquadCatalog,
        PanelSubscriptionRevoker,
        TrialRevocationService,
        PurchaseRollbackService,
        PanelTrafficUsage,
        TrialCaptcha,
    )
    use_cases = provide_all(
        ListSubscriptionsUseCase,
        GetSubscriptionUseCase,
        GetSubscriptionListStatsUseCase,
        UpdateSubscriptionUseCase,
        ExtendSubscriptionUseCase,
        AdminDeleteAllDevicesUseCase,
        AdminDeleteDeviceUseCase,
        AdminListDevicesUseCase,
        AdminReissueSubscriptionUseCase,
        ResetSubscriptionTrafficUseCase,
        SetSubscriptionEnabledUseCase,
        PlaceSubscriptionHoldUseCase,
        PlaceSilentHoldUseCase,
        LiftSubscriptionHoldUseCase,
        ChangeSubscriptionPlanUseCase,
        GrantSubscriptionUseCase,
        DeleteSubscriptionUseCase,
        DeleteUserSubscriptionsUseCase,
        GetAvailableTrialUseCase,
        ActivateTrialSubscriptionUseCase,
        ApplyChannelMembershipUseCase,
        RevokeBlockedTrialUseCase,
        ListDevicesUseCase,
        RenameDeviceUseCase,
        DeleteDeviceUseCase,
        DeleteAllDevicesUseCase,
        GrantAddOnUseCase,
        ApplyBlacklistSubscriptionActionUseCase,
        LiftBlacklistSwitchOffsUseCase,
        PurchaseSubscriptionUseCase,
        ReissueSubscriptionUseCase,
        SyncSubscriptionStatusUseCase,
        ListActivePlansUseCase,
        HandleRemnawaveWebhookUseCase,
        ProcessRemnawaveWebhookUseCase,
        PublishPanelEventUseCase,
        ListOwnActiveSubscriptionsUseCase,
        ListOwnSubscriptionsUseCase,
        ListOwnSubscriptionsUsageUseCase,
        GetTrafficResetAnchorUseCase,
        FulfillPurchaseUseCase,
        GetPanelSyncStatusUseCase,
        GetSubscriptionPanelDiffUseCase,
        GetUserPanelCandidatesUseCase,
        LookupPanelUserUseCase,
        LinkPanelUserUseCase,
        ListMissingPanelSquadsUseCase,
        ListPanelSquadsUseCase,
        PullSubscriptionFromPanelUseCase,
        PushSubscriptionToPanelUseCase,
        StartPanelSyncFromUseCase,
        StartPanelSyncToUseCase,
        SyncAllFromPanelUseCase,
        SyncAllToPanelUseCase,
        PruneIdempotencyKeysUseCase,
        EnterGraceUseCase,
        EndGraceUseCase,
        RestoreDuePanelConfigsUseCase,
        SweepGraceUseCase,
        SweepSubscriptionHoldsUseCase,
        WarnOfExpiryDisableUseCase,
        DisableExpiredSubscriptionUseCase,
        SweepExpiryDisableUseCase,
        StartSubscriptionBulkDeleteUseCase,
        StartSubscriptionBulkExtendUseCase,
        RunSubscriptionBulkLaneUseCase,
        GetSubscriptionBulkJobUseCase,
    )
    subscription_revoker = alias(source=PanelSubscriptionRevoker, provides=SubscriptionRevoker)

    @provide(scope=Scope.APP)
    def purchase_subscription_dispatch(self) -> PurchaseSubscriptionDispatch:
        return cast(PurchaseSubscriptionDispatch, purchase_subscription_task)

    @provide(scope=Scope.APP)
    def grant_addon_dispatch(self) -> GrantAddOnDispatch:
        return cast(GrantAddOnDispatch, grant_addon_task)

    @provide(scope=Scope.APP)
    def panel_sync_dispatch(self) -> PanelSyncDispatch:
        return cast(PanelSyncDispatch, run_panel_sync_task)

    @provide(scope=Scope.APP)
    def process_remnawave_webhook_dispatch(self) -> ProcessRemnawaveWebhookDispatch:
        return cast(ProcessRemnawaveWebhookDispatch, process_remnawave_webhook_task)

    @provide(scope=Scope.APP)
    def subscription_bulk_lane_dispatch(self) -> SubscriptionBulkLaneDispatch:
        return cast(SubscriptionBulkLaneDispatch, run_subscription_bulk_lane_task)


def get_subscriptions_providers() -> list[Provider]:
    return [SubscriptionsProvider()]
