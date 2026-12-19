from typing import Final, Optional

from aiogram import F, Router
from aiogram.enums import ParseMode
from aiogram.filters import CommandStart
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message, User
from dishka import FromDishka
from fluentogram import TranslatorHub, TranslatorRunner
from loguru import logger

from app.core.config import AppConfig
from app.core.constants import (
    TELEGRAM_LINK_CONFIRM_PREFIX,
    TELEGRAM_LINK_DECLINE_PREFIX,
    TELEGRAM_SIGNIN_CONFIRM_PREFIX,
    TELEGRAM_SIGNIN_DECLINE_PREFIX,
    TTL_5M,
    WEBAUTH_START_PREFIX,
)
from app.core.enums import Locale
from app.core.utils.telegram_text import plain_to_html
from app.modules.cabinet_auth import (
    AnswerBotSignInUseCase,
    DescribeBotSignInUseCase,
    IssueBotSignInLinkUseCase,
    TelegramProfileDto,
)
from app.modules.identity_links import AnswerTelegramLinkUseCase, DescribeTelegramLinkUseCase
from app.modules.notifications import telegram_card
from app.modules.users import UserDto
from app.telegram.dialogs.rendering import label_with_icon
from app.telegram.i18n import get_translator, telegram_locale
from app.telegram.notice import answer_notice, delete_later

_WEBAUTH_PAYLOAD: Final[str] = rf"^{WEBAUTH_START_PREFIX}[A-Za-z0-9_-]{{20,64}}$"

router = Router(name=__name__)


def _runner(i18n: TranslatorHub, user: Optional[UserDto], from_user: User) -> TranslatorRunner:
    # a link start from a Telegram without an account arrives with no user
    if user is not None:
        return get_translator(i18n, user)
    locale = telegram_locale(i18n, from_user.language_code)
    return i18n.get_translator_by_locale((locale or Locale(i18n.root_locale)).value)


def _profile(from_user: User) -> TelegramProfileDto:
    return TelegramProfileDto(
        telegram_id=from_user.id,
        name=from_user.full_name,
        username=from_user.username,
        language=from_user.language_code,
    )


async def _ask(
    message: Message,
    runner: TranslatorRunner,
    text_html: str,
    kind: str,
    prefixes: tuple[str, str],
    start: str,
) -> None:
    confirm, decline = prefixes
    sent = await message.answer(
        text_html,
        parse_mode=ParseMode.HTML,
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[
                [
                    label_with_icon(runner, f"btn-{kind}.confirm").inline_button(
                        callback_data=f"{confirm}{start}"
                    ),
                    label_with_icon(runner, f"btn-{kind}.decline").inline_button(
                        callback_data=f"{decline}{start}"
                    ),
                ]
            ]
        ),
    )
    delete_later(sent, TTL_5M)


@router.message(CommandStart(deep_link=True, magic=F.args.regexp(_WEBAUTH_PAYLOAD)))
async def on_start_webauth(
    message: Message,
    issue_link: FromDishka[IssueBotSignInLinkUseCase],
    i18n: FromDishka[TranslatorHub],
    user: Optional[UserDto] = None,
    *,
    config: FromDishka[AppConfig],
    describe_link: FromDishka[DescribeTelegramLinkUseCase],
    describe_signin: FromDishka[DescribeBotSignInUseCase],
    answer_link: FromDishka[AnswerTelegramLinkUseCase],
) -> None:
    if message.from_user is None:
        return
    runner = _runner(i18n, user, message.from_user)
    start = (message.text or "").split(maxsplit=1)[-1].removeprefix(WEBAUTH_START_PREFIX)
    request = await describe_link.execute(start)
    if request is not None:
        # confirmed here, finished in the cabinet tab that asked: whichever browser
        # Telegram would open a link in plays no part
        taken = user is not None and user.id != request.user_id
        if request.is_staff and taken:
            # a staff account never merges: asking to confirm would only end in a refusal
            await answer_link.execute(start, None, taken=True)
            await answer_notice(message, runner.get("ntf-cabinet-link.staff-taken"), important=True)
            return
        if request.is_staff:
            text = "ntf-cabinet-link.confirm-staff"
        elif taken:
            text = "ntf-cabinet-link.confirm-merge"
        else:
            text = "ntf-cabinet-link.confirm"
        await _ask(
            message,
            runner,
            telegram_card(
                runner.get("ntf-cabinet-link.confirm-title"),
                runner.get(text),
                emoji="",
                blocks=[
                    ("", "", [(runner.get("ntf-cabinet-link.account"), request.account, False)])
                ],
                footer=runner.get("ntf-cabinet-link.confirm-footer"),
            ),
            "cabinet-link",
            (TELEGRAM_LINK_CONFIRM_PREFIX, TELEGRAM_LINK_DECLINE_PREFIX),
            start,
        )
        return
    if not config.cabinet.url:
        logger.warning("Bot sign-in link requested, but CABINET_DOMAIN is not set")
        await answer_notice(message, runner.get("ntf-cabinet-login.unavailable"), important=True)
        return
    signin = await describe_signin.execute(start)
    if signin is not None:
        # same as a link: the tab that asked gets the session, so no URL to open anywhere
        await _ask(
            message,
            runner,
            telegram_card(
                runner.get("ntf-cabinet-login.confirm-title"),
                runner.get("ntf-cabinet-login.confirm"),
                emoji="",
                blocks=[
                    (
                        "",
                        "",
                        [
                            (runner.get("ntf-cabinet-login.device"), signin.device or "", False),
                            (runner.get("ntf-cabinet-login.ip"), signin.ip, True),
                        ],
                    )
                ],
                footer=runner.get("ntf-cabinet-login.confirm-footer"),
            ),
            "cabinet-login",
            (TELEGRAM_SIGNIN_CONFIRM_PREFIX, TELEGRAM_SIGNIN_DECLINE_PREFIX),
            start,
        )
        return
    # the link lands only in this chat, so whoever handed out the start link gains nothing
    link = await issue_link.execute(start, _profile(message.from_user))
    if link is None:
        await answer_notice(message, runner.get("ntf-cabinet-login.expired"))
        return
    prefix = "cabinet-link" if link.is_link else "cabinet-login"
    sent = await message.answer(
        plain_to_html(runner.get(f"ntf-{prefix}.link")),
        parse_mode=ParseMode.HTML,
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[
                [label_with_icon(runner, f"btn-{prefix}.open").inline_button(url=link.url)]
            ]
        ),
    )
    # gone with the link's own lifetime: a spent or expired button only misleads
    delete_later(sent, TTL_5M)


def _answer_text(runner: TranslatorRunner, kind: str, answered: bool, confirm: bool) -> str:
    if not answered:
        return plain_to_html(runner.get(f"ntf-{kind}.expired"))
    if confirm:
        return telegram_card(
            runner.get(f"ntf-{kind}.confirmed-title"), runner.get(f"ntf-{kind}.confirmed"), emoji=""
        )
    return telegram_card(runner.get(f"ntf-{kind}.declined"), "", emoji="")


async def _show_answer(callback: CallbackQuery, text_html: str) -> None:
    if isinstance(callback.message, Message):
        # no reply_markup: the buttons go, a second tap has nothing to answer
        await callback.message.edit_text(text_html, parse_mode=ParseMode.HTML)
    await callback.answer()


@router.callback_query(
    F.data.startswith((TELEGRAM_SIGNIN_CONFIRM_PREFIX, TELEGRAM_SIGNIN_DECLINE_PREFIX))
)
async def on_signin_answer(
    callback: CallbackQuery,
    answer_signin: FromDishka[AnswerBotSignInUseCase],
    i18n: FromDishka[TranslatorHub],
    user: Optional[UserDto] = None,
) -> None:
    data = callback.data or ""
    confirm = data.startswith(TELEGRAM_SIGNIN_CONFIRM_PREFIX)
    start = data.removeprefix(TELEGRAM_SIGNIN_CONFIRM_PREFIX).removeprefix(
        TELEGRAM_SIGNIN_DECLINE_PREFIX
    )
    answered = await answer_signin.execute(start, _profile(callback.from_user) if confirm else None)
    await _show_answer(
        callback,
        _answer_text(_runner(i18n, user, callback.from_user), "cabinet-login", answered, confirm),
    )


@router.callback_query(
    F.data.startswith((TELEGRAM_LINK_CONFIRM_PREFIX, TELEGRAM_LINK_DECLINE_PREFIX))
)
async def on_link_answer(
    callback: CallbackQuery,
    answer_link: FromDishka[AnswerTelegramLinkUseCase],
    i18n: FromDishka[TranslatorHub],
    user: Optional[UserDto] = None,
) -> None:
    data = callback.data or ""
    confirm = data.startswith(TELEGRAM_LINK_CONFIRM_PREFIX)
    start = data.removeprefix(TELEGRAM_LINK_CONFIRM_PREFIX).removeprefix(
        TELEGRAM_LINK_DECLINE_PREFIX
    )
    answered = await answer_link.execute(start, _profile(callback.from_user) if confirm else None)
    await _show_answer(
        callback,
        _answer_text(_runner(i18n, user, callback.from_user), "cabinet-link", answered, confirm),
    )
