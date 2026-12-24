import importlib
import inspect
import pkgutil

import app.modules
from app.core.security.permissions import Permission
from app.core.usecase import UseCase

_BUNDLED_EXCEPTIONS = frozenset(
    {Permission.ADMINS_MANAGE, Permission.API_TOKENS_MANAGE, Permission.OWN_ACCOUNT_MANAGE}
)

# helpers of one operation, gated by that operation's permission: nobody grants a
# page's summary without its list, a reset without the edit, a generated code
# or a preview without the form it fills
_COMPANIONS = frozenset(
    {
        # summaries and stats of a page
        "GetUserListStatsUseCase",
        "GetSubscriptionListStatsUseCase",
        "GetPromocodeSummaryUseCase",
        "GetBroadcastSummaryUseCase",
        "GetTransactionSummaryUseCase",
        "GetRecurringPaymentSummaryUseCase",
        "GetReferralSummaryUseCase",
        "GetBackupStatsUseCase",
        "GetAdvertisingSummaryUseCase",
        "GetAdLinkStatsUseCase",
        # resets to the shipped default
        "ResetLoyaltySettingsUseCase",
        "ResetReferralSettingsUseCase",
        "ResetAppearanceSettingsUseCase",
        "ResetConnectGuideUseCase",
        "RestoreDefaultBannerUseCase",
        "ResetDialogWindowUseCase",
        "ResetTranslationUseCase",
        # generated codes and previews
        "GeneratePromocodeCodeUseCase",
        "GenerateAdLinkCodeUseCase",
        "PreviewBroadcastAudienceUseCase",
        "PreviewBroadcastEmailUseCase",
        "PreviewPricingChangeUseCase",
        # the disable route's indefinite hold
        "PlaceSilentHoldUseCase",
        # a narrower form of the expiry edit
        "ExtendSubscriptionUseCase",
        # a narrower form of the bot requirements edit, which takes the channel too
        "UpdateTelegramChannelUseCase",
        # a bulk job's progress, readable with the list it was selected from
        "GetSubscriptionBulkJobUseCase",
        "GetUserBulkJobUseCase",
    }
)


def _discover_use_case_classes() -> list[type[UseCase]]:
    classes: list[type[UseCase]] = []
    for module_info in pkgutil.iter_modules(app.modules.__path__):
        try:
            usecases_pkg = importlib.import_module(f"app.modules.{module_info.name}.usecases")
        except ModuleNotFoundError:
            continue
        for sub_info in pkgutil.walk_packages(
            usecases_pkg.__path__, prefix=f"{usecases_pkg.__name__}."
        ):
            submodule = importlib.import_module(sub_info.name)
            for _, obj in inspect.getmembers(submodule, inspect.isclass):
                if (
                    issubclass(obj, UseCase)
                    and obj is not UseCase
                    and obj.__module__ == submodule.__name__
                ):
                    classes.append(obj)
    return classes


def _owners(classes: list[type[UseCase]]) -> dict[Permission, list[str]]:
    by_permission: dict[Permission, list[str]] = {}
    for cls in classes:
        permission = cls.required_permission
        if (
            permission is None
            or permission is Permission.PUBLIC
            or permission in _BUNDLED_EXCEPTIONS
        ):
            continue
        by_permission.setdefault(permission, []).append(cls.__qualname__)
    return by_permission


def test_required_permission_is_unique_per_use_case() -> None:
    # A shared required_permission means an OWNER can't grant one usecase without
    # the other, and an API token can't be scoped to less than the bundle
    duplicates = {
        permission: names
        for permission, names in _owners(_discover_use_case_classes()).items()
        if len([name for name in names if name not in _COMPANIONS]) > 1
    }
    assert duplicates == {}, f"required_permission shared across usecases: {duplicates}"


def test_every_companion_shares_its_operation_permission() -> None:
    owners = _owners(_discover_use_case_classes())
    shared = {name for names in owners.values() if len(names) > 1 for name in names}
    assert _COMPANIONS <= shared, f"not sharing a permission: {_COMPANIONS - shared}"


def test_discovery_actually_found_use_cases() -> None:
    # guards the guard: zero usecases found would pass the checks above trivially
    assert len(_discover_use_case_classes()) > 20


def test_public_permission_is_exempt_from_uniqueness() -> None:
    class _FakeUseCaseA(UseCase[None, None]):
        required_permission = Permission.PUBLIC

        async def _execute(self, actor, data):  # type: ignore[no-untyped-def]
            return None

    class _FakeUseCaseB(UseCase[None, None]):
        required_permission = Permission.PUBLIC

        async def _execute(self, actor, data):  # type: ignore[no-untyped-def]
            return None

    assert _owners([_FakeUseCaseA, _FakeUseCaseB]) == {}
