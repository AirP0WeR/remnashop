from aiogram import Bot, F, Router
from aiogram.enums import ParseMode
from aiogram.types import (
    InlineKeyboardMarkup,
    InlineQuery,
    InlineQueryResultArticle,
    InputTextMessageContent,
)
from dishka import FromDishka
from fluentogram import TranslatorHub

from app.core.constants import INLINE_INVITE_QUERY
from app.core.utils.telegram_text import plain_to_html, premium_emoji_glyphs
from app.modules.referrals import (
    CreateOwnReferralInviteUseCase,
    GetOwnReferralStatsUseCase,
    GetReferralSettingsUseCase,
    ListOwnReferralInvitesUseCase,
)
from app.modules.users import FindTelegramUserUseCase
from app.telegram.dialogs.rendering import label_with_icon
from app.telegram.i18n import get_translator
from app.telegram.routers.referrals.getters import (
    own_referral_links,
    referral_url,
    shared_referral_code,
)

router = Router(name=__name__)


@router.inline_query(F.query == INLINE_INVITE_QUERY)
async def on_invite_query(
    inline_query: InlineQuery,
    bot: Bot,
    find_user: FromDishka[FindTelegramUserUseCase],
    get_referral_settings: FromDishka[GetReferralSettingsUseCase],
    get_own_referral_stats: FromDishka[GetOwnReferralStatsUseCase],
    list_own_referral_invites: FromDishka[ListOwnReferralInvitesUseCase],
    create_own_referral_invite: FromDishka[CreateOwnReferralInviteUseCase],
    i18n: FromDishka[TranslatorHub],
) -> None:
    # inline queries skip the user middleware: the account is looked up here
    user = await find_user.system(inline_query.from_user.id)
    if user is None or user.is_blocked or not (await get_referral_settings.system()).enabled:
        await inline_query.answer([], cache_time=0, is_personal=True)
        return
    stats = await get_own_referral_stats(user)
    links = await own_referral_links(
        user, stats, list_own_referral_invites, create_own_referral_invite
    )
    code = shared_referral_code(stats, links)
    me = await bot.me()
    if not code or not me.username:
        await inline_query.answer([], cache_time=0, is_personal=True)
        return
    runner = get_translator(i18n, user)
    url = referral_url(me.username, code)
    await inline_query.answer(
        [
            InlineQueryResultArticle(
                id=code,
                title=premium_emoji_glyphs(runner.get("inline-invite.title")),
                description=premium_emoji_glyphs(runner.get("inline-invite.description")),
                input_message_content=InputTextMessageContent(
                    message_text=plain_to_html(
                        runner.get("inline-invite.message", bot_name=me.first_name)
                    ),
                    parse_mode=ParseMode.HTML,
                ),
                reply_markup=InlineKeyboardMarkup(
                    inline_keyboard=[
                        [label_with_icon(runner, "btn-inline-invite.start").inline_button(url=url)]
                    ]
                ),
            )
        ],
        cache_time=0,
        is_personal=True,
    )
