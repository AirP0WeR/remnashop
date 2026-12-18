from typing import Final, Union

from app.core.config import AppConfig
from app.core.enums import LegalDocumentKind, Locale, PurchaseChannel
from app.modules.legal import LegalDocumentTexts
from app.modules.notifications import NotificationRenderer, NotificationRendererFactory
from app.modules.recurring_payments import (
    RecurringTermsTextDto,
)

_SUMMARY_KEY: Final[str] = "recurring-terms-summary"
_TEXT_KEY: Final[str] = "recurring-terms-text"
_SAVED_CARD_KEY: Final[str] = "recurring-terms-saved-card"
_SHIPPED_LOCALES: Final[tuple[Locale, ...]] = (Locale.RU, Locale.EN)

_SHIPPED: Final[dict[str, NotificationRenderer]] = {}


class RecurringTermsTextRenderer:
    def __init__(
        self,
        renderer_factory: NotificationRendererFactory,
        config: AppConfig,
        legal_document_texts: LegalDocumentTexts,
    ) -> None:
        self._renderer_factory = renderer_factory
        self._config = config
        self._legal_document_texts = legal_document_texts

    async def render(
        self, locale: Locale, channel: PurchaseChannel, args: dict[str, Union[str, int]]
    ) -> RecurringTermsTextDto:
        renderer = await self._renderer_factory.build()
        rendered = self._render(renderer, locale, args)
        if not (rendered.summary and rendered.text):
            # a customer never consents to an empty text, even with the keys deleted
            rendered = self._render(self._shipped(), locale, args)
        if args.get("one_tap") == "yes":
            # its own key: a shop that rewrote the figures still names the saved card
            line = (
                renderer.render_message(locale, _SAVED_CARD_KEY, args).strip()
                or self._shipped().render_message(locale, _SAVED_CARD_KEY, args).strip()
            )
            rendered = RecurringTermsTextDto(
                summary=rendered.summary, text=f"{rendered.text}\n{line}"
            )
        # the purchase's figures, then the shop's terms document where it shows one
        document = await self._legal_document_texts.body(
            LegalDocumentKind.RECURRING_TERMS, channel, locale
        )
        if document is None:
            return rendered
        return RecurringTermsTextDto(
            summary=rendered.summary, text=f"{rendered.text}\n\n{document}"
        )

    @staticmethod
    def _render(
        renderer: NotificationRenderer, locale: Locale, args: dict[str, Union[str, int]]
    ) -> RecurringTermsTextDto:
        return RecurringTermsTextDto(
            summary=renderer.render_message(locale, _SUMMARY_KEY, args).strip(),
            text=renderer.render_message(locale, _TEXT_KEY, args).strip(),
        )

    def _shipped(self) -> NotificationRenderer:
        if "all" not in _SHIPPED:
            texts = {
                locale: (
                    self._config.translations_dir / locale.value / "notifications.ftl"
                ).read_text(encoding="utf-8")
                for locale in _SHIPPED_LOCALES
            }
            _SHIPPED["all"] = NotificationRenderer(texts, default_locale=Locale.EN)
        return _SHIPPED["all"]
