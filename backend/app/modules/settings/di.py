from dishka import Provider, Scope, provide, provide_all

from app.modules.settings.bot_commands_sync import BotCommandsPusher
from app.modules.settings.repository import SettingsRepository
from app.modules.settings.usecases import (
    DeleteAppearanceImageUseCase,
    GetAccessSettingsUseCase,
    GetAppearanceThemeUseCase,
    GetBotCommandsUseCase,
    GetBotLogsUseCase,
    GetBotRequirementsUseCase,
    GetBotSettingsUseCase,
    GetBotStatusUseCase,
    GetCabinetAuthSettingsUseCase,
    GetCabinetSettingsUseCase,
    GetEmailSettingsUseCase,
    GetGraceSettingsUseCase,
    GetOAuthSettingsUseCase,
    GetPublicAppearanceImageUseCase,
    GetPublicAppearanceUseCase,
    GetReviewAccessUseCase,
    GetShopContactsUseCase,
    GetShopSettingsUseCase,
    GetShopTimezoneUseCase,
    IssueReviewAccessUseCase,
    RemoveBotProxyUseCase,
    ReportBotStatusUseCase,
    ResetAppearanceSettingsUseCase,
    ResetBulkEmailSettingsUseCase,
    ResetEmailSettingsUseCase,
    RestartBotUseCase,
    RevokeReviewAccessUseCase,
    SetBotProxyUseCase,
    UpdateAccessSettingsUseCase,
    UpdateAppearanceSettingsUseCase,
    UpdateAppearanceThemeUseCase,
    UpdateBotCommandsUseCase,
    UpdateBotRequirementsUseCase,
    UpdateBotSettingsUseCase,
    UpdateCabinetAuthSettingsUseCase,
    UpdateEmailSettingsUseCase,
    UpdateGraceSettingsUseCase,
    UpdateOAuthSettingsUseCase,
    UpdateReviewAccessUseCase,
    UpdateShopSettingsUseCase,
    UpdateTelegramChannelUseCase,
    UploadAppearanceImageUseCase,
)
from app.modules.translations import BotCommandsSync


class SettingsProvider(Provider):
    scope = Scope.REQUEST

    settings_repository = provide(SettingsRepository)
    use_cases = provide_all(
        GetReviewAccessUseCase,
        IssueReviewAccessUseCase,
        RevokeReviewAccessUseCase,
        UpdateReviewAccessUseCase,
        GetBotSettingsUseCase,
        GetBotStatusUseCase,
        GetBotLogsUseCase,
        UpdateBotSettingsUseCase,
        RestartBotUseCase,
        ReportBotStatusUseCase,
        SetBotProxyUseCase,
        RemoveBotProxyUseCase,
        GetGraceSettingsUseCase,
        GetShopSettingsUseCase,
        GetShopContactsUseCase,
        GetShopTimezoneUseCase,
        GetCabinetSettingsUseCase,
        GetAccessSettingsUseCase,
        UpdateAccessSettingsUseCase,
        GetEmailSettingsUseCase,
        UpdateEmailSettingsUseCase,
        GetCabinetAuthSettingsUseCase,
        UpdateCabinetAuthSettingsUseCase,
        GetBotRequirementsUseCase,
        UpdateBotRequirementsUseCase,
        UpdateGraceSettingsUseCase,
        UpdateShopSettingsUseCase,
        UpdateTelegramChannelUseCase,
        GetOAuthSettingsUseCase,
        UpdateOAuthSettingsUseCase,
        GetBotCommandsUseCase,
        UpdateBotCommandsUseCase,
        GetPublicAppearanceUseCase,
        GetPublicAppearanceImageUseCase,
        UpdateAppearanceSettingsUseCase,
        UpdateAppearanceThemeUseCase,
        GetAppearanceThemeUseCase,
        ResetAppearanceSettingsUseCase,
        UploadAppearanceImageUseCase,
        DeleteAppearanceImageUseCase,
        ResetBulkEmailSettingsUseCase,
        ResetEmailSettingsUseCase,
    )
    bot_commands_sync = provide(BotCommandsPusher, provides=BotCommandsSync)


def get_settings_providers() -> list[Provider]:
    return [SettingsProvider()]
