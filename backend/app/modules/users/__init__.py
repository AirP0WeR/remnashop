from app.modules.users.bot_blocked import mark_bot_blocked
from app.modules.users.bulk_authority import BulkAuthority
from app.modules.users.di import get_users_providers
from app.modules.users.display_name import clean_display_name
from app.modules.users.dto import (
    CabinetSignInMethod,
    CreateUserDto,
    FirstTouchDto,
    RegisterCabinetUserDto,
    RegisterTelegramUserDto,
    RegistrationSnapshotDto,
    SetBotBlockedDto,
    SetMarketingOptOutDto,
    UpdateUserDto,
    UserDto,
    UserListItemDto,
)
from app.modules.users.events import (
    CabinetUserRegisteredEvent,
    TelegramUserRegisteredEvent,
    UserBlockChangedEvent,
    UserDeletedEvent,
    UsersBulkUnblockedEvent,
)
from app.modules.users.last_seen import last_seen_is_stale
from app.modules.users.listing import detail_roles
from app.modules.users.ports import (
    OAuthIdentityLookup,
    PasskeyRevoker,
    PromocodeLiveness,
    ReferralCodeRedeemer,
    SavedMethodEraser,
    SessionRevoker,
    SignInMethodCheck,
    SubscriptionRevoker,
)
from app.modules.users.repository import UserRepository, generate_referral_code
from app.modules.users.schemas import (
    CurrentUserResponse,
    UserListItemResponse,
    UserResponse,
    to_current_user_response,
)
from app.modules.users.stats_repository import UserStatsRepository
from app.modules.users.unsubscribe import unsubscribe_token
from app.modules.users.usecases import (
    FindTelegramUserUseCase,
    RegisterCabinetUserUseCase,
    RegisterTelegramUserUseCase,
    SetBotBlockedUseCase,
    SetMarketingOptOutUseCase,
)
from app.modules.users.visibility import (
    assert_manageable,
    assert_own_or_manageable,
    get_visible_target,
    visible_user,
)

__all__ = [
    "BulkAuthority",
    "CabinetSignInMethod",
    "CabinetUserRegisteredEvent",
    "CreateUserDto",
    "CurrentUserResponse",
    "FindTelegramUserUseCase",
    "FirstTouchDto",
    "OAuthIdentityLookup",
    "PasskeyRevoker",
    "PromocodeLiveness",
    "ReferralCodeRedeemer",
    "RegisterCabinetUserDto",
    "RegisterCabinetUserUseCase",
    "RegisterTelegramUserDto",
    "RegisterTelegramUserUseCase",
    "RegistrationSnapshotDto",
    "SavedMethodEraser",
    "SessionRevoker",
    "SetBotBlockedDto",
    "SetBotBlockedUseCase",
    "SetMarketingOptOutDto",
    "SetMarketingOptOutUseCase",
    "SignInMethodCheck",
    "SubscriptionRevoker",
    "TelegramUserRegisteredEvent",
    "UpdateUserDto",
    "UserBlockChangedEvent",
    "UserDeletedEvent",
    "UserDto",
    "UserListItemDto",
    "UserListItemResponse",
    "UserRepository",
    "UserResponse",
    "UserStatsRepository",
    "UsersBulkUnblockedEvent",
    "assert_manageable",
    "assert_own_or_manageable",
    "clean_display_name",
    "detail_roles",
    "generate_referral_code",
    "get_users_providers",
    "get_visible_target",
    "last_seen_is_stale",
    "mark_bot_blocked",
    "to_current_user_response",
    "unsubscribe_token",
    "visible_user",
]
