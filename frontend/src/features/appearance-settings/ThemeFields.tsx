import { RotateCcw } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import type { ParseKeys } from "i18next";

import {
  type AppearanceSettings,
  type AppearanceTarget,
  THEME_COLOR_DEFAULTS,
  type ThemeColor,
  type ThemeColors,
  updateAppearanceTheme,
} from "@entities/appearance/api";
import type { ThemePreview } from "@entities/appearance/context";
import { useAppearancePreview } from "@entities/appearance/use-appearance";
import { EYEBROW_CLASS, GLASS_INNER_CARD_CLASS } from "@shared/ui/classes";
import { ColorPickerField } from "@shared/ui/ColorPickerField";
import { TextArea } from "@shared/ui/glass/Input";
import { IconButton } from "@shared/ui/IconButton";

// mirrors the backend's _CUSTOM_CSS_MAX_LENGTH
const CUSTOM_CSS_MAX_LENGTH = 20_000;

const THEME_COLORS = Object.keys(THEME_COLOR_DEFAULTS) as ThemeColor[];

function sameTheme(a: ThemePreview, b: ThemePreview): boolean {
  return a.css === b.css && THEME_COLORS.every((name) => (a.colors[name] ?? null) === (b.colors[name] ?? null));
}

export interface ThemeDraft {
  shown: ThemePreview | null;
  /** a color or CSS is saved: the advanced settings start open */
  isSet: boolean;
  isDefault: boolean;
  dirty: boolean;
  edit: (next: Partial<ThemePreview>) => void;
  discard: () => void;
  /** the target's settings after the save; null when nothing changed */
  save: () => Promise<AppearanceSettings | null>;
}

/** A target's theme colors and custom CSS; the dashboard's own are previewed live until saved. */
export function useThemeDraft(target: AppearanceTarget, data: AppearanceSettings | null): ThemeDraft {
  const active = target === "dashboard";
  const { setPreviewTheme } = useAppearancePreview();
  // null: untouched, the saved theme shows
  const [draft, setDraft] = useState<ThemePreview | null>(null);

  const saved = useMemo<ThemePreview | null>(
    () => (data ? { colors: data.theme_colors, css: data.custom_css ?? "" } : null),
    [data],
  );
  const shown = draft ?? saved;

  // a draft stays until the saved theme catches up with it, so a save doesn't flash the old one
  useEffect(() => {
    if (draft && saved && sameTheme(draft, saved)) setDraft(null);
  }, [draft, saved]);

  useEffect(() => {
    if (active) setPreviewTheme(draft);
  }, [active, draft, setPreviewTheme]);

  // AppearanceProvider outlives the form: leaving unsaved drops the preview
  useEffect(() => {
    if (!active) return;
    return () => setPreviewTheme(null);
  }, [active, setPreviewTheme]);

  const isEmpty = (theme: ThemePreview | null) =>
    !theme || (THEME_COLORS.every((name) => !theme.colors[name]) && theme.css === "");

  return {
    shown,
    isSet: !isEmpty(saved),
    isDefault: isEmpty(shown),
    dirty: draft !== null && saved !== null && !sameTheme(draft, saved),
    edit: (next) => shown && setDraft({ ...shown, ...next }),
    discard: () => setDraft(null),
    save: async () =>
      draft ? updateAppearanceTheme(target, { theme_colors: draft.colors, custom_css: draft.css }) : null,
  };
}

export function ThemeFields({ theme, target }: { theme: ThemeDraft; target: AppearanceTarget }) {
  const { t, i18n } = useTranslation();
  const { shown, edit } = theme;
  if (!shown) return null;

  const setColor = (name: ThemeColor, value: string | null) => {
    const colors: ThemeColors = { ...shown.colors };
    if (value === null) delete colors[name];
    else colors[name] = value;
    edit({ colors });
  };

  return (
    <div className="grid gap-3 lg:grid-cols-2">
      <div className={`flex flex-col gap-1.5 p-3.5 ${GLASS_INNER_CARD_CLASS}`}>
        <p className={`${EYEBROW_CLASS} mb-1.5`}>{t("settings.appearance.theme.colorsLabel")}</p>
        {THEME_COLORS.map((name) => {
          const pinned = shown.colors[name];
          return (
            <div
              key={name}
              className={`flex items-center gap-2.5 rounded-full py-1 pr-1.5 pl-1 ${pinned ? "bg-accent" : ""}`}
            >
              <ColorPickerField
                alpha
                value={pinned ?? THEME_COLOR_DEFAULTS[name]}
                onChange={(value) => setColor(name, value)}
              />
              <div className="flex min-w-0 flex-1 flex-col">
                <span className="truncate text-sm text-foreground">
                  {t(`settings.appearance.theme.colors.${name}` as ParseKeys)}
                </span>
                <span className="truncate font-mono text-xs text-muted-foreground">--color-{name}</span>
              </div>
              <span className="w-20 font-mono text-xs text-foreground">{pinned ?? THEME_COLOR_DEFAULTS[name]}</span>
              <IconButton size="7" onClick={() => setColor(name, null)} disabled={!pinned}>
                <RotateCcw className="size-3.5" />
              </IconButton>
            </div>
          );
        })}
      </div>

      <div className={`flex flex-col gap-2 p-3.5 ${GLASS_INNER_CARD_CLASS}`}>
        <div className="flex items-center justify-between gap-3">
          <p className={EYEBROW_CLASS}>{t("settings.appearance.theme.cssLabel")}</p>
          <span className="text-xs text-muted-foreground">
            {shown.css.length.toLocaleString(i18n.language)} / {CUSTOM_CSS_MAX_LENGTH.toLocaleString(i18n.language)}
          </span>
        </div>
        <TextArea
          mono
          rows={16}
          spellCheck={false}
          maxLength={CUSTOM_CSS_MAX_LENGTH}
          value={shown.css}
          onChange={(event) => edit({ css: event.target.value })}
          className="flex-1"
        />
        <p className="text-xs text-muted-foreground">{t(target === "dashboard" ? "settings.appearance.theme.cssHint" : "settings.appearance.theme.cssHintCabinet")}</p>
      </div>
    </div>
  );
}
