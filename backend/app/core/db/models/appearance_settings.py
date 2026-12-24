from typing import Optional

from sqlalchemy import Boolean, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db.base import BaseSql
from app.core.db.timestamp import TimestampMixin
from app.core.enums import BackgroundMode


class AppearanceSettings(BaseSql, TimestampMixin):
    __tablename__ = "appearance_settings"

    # one row per AppearanceTarget: 1 = dashboard, 2 = cabinet
    id: Mapped[int] = mapped_column(primary_key=True)

    brand_name: Mapped[Optional[str]] = mapped_column(String(64))
    primary_color: Mapped[Optional[str]] = mapped_column(String(7))
    # the background's base color; None: derived from the accent
    shader_base: Mapped[Optional[str]] = mapped_column(String(7))
    # 3 tones pinned by hand, None items derived from the base; set as one unit
    shader_tones: Mapped[Optional[list[Optional[str]]]] = mapped_column(JSONB)
    background_mode: Mapped[BackgroundMode] = mapped_column(
        default=BackgroundMode.ANIMATED, server_default="ANIMATED"
    )
    snow_enabled: Mapped[bool] = mapped_column(Boolean(), default=False, server_default="false")
    snow_drifts_enabled: Mapped[bool] = mapped_column(
        Boolean(), default=False, server_default="false"
    )
    # off: the colors and the CSS stay stored but aren't served to the frontends
    theme_enabled: Mapped[bool] = mapped_column(Boolean(), default=False, server_default="false")
    # ThemeColor value -> hex, always replaced whole
    theme_colors: Mapped[Optional[dict[str, str]]] = mapped_column(JSONB)
    custom_css: Mapped[Optional[str]] = mapped_column(Text)

    logo_content_type: Mapped[Optional[str]] = mapped_column(String(32))
    logo_extension: Mapped[Optional[str]] = mapped_column(String(8))
    favicon_content_type: Mapped[Optional[str]] = mapped_column(String(32))
    favicon_extension: Mapped[Optional[str]] = mapped_column(String(8))
    app_icon_content_type: Mapped[Optional[str]] = mapped_column(String(32))
    app_icon_extension: Mapped[Optional[str]] = mapped_column(String(8))
    # set by the admin: an edge-to-edge icon would lose its corners to Android's mask
    app_icon_maskable: Mapped[bool] = mapped_column(
        Boolean(), default=False, server_default="false"
    )
