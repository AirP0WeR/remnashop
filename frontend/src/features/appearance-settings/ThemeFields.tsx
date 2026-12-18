import { RotateCcw } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import type { ParseKeys } from "i18next";

import {
  type AppearanceTarget,
  type AppearanceTheme,
  getAppearanceTheme,
  THEME_COLOR_DEFAULTS,
  type ThemeColor,
  type ThemeColors,
  updateAppearanceTheme,
} from "@entities/appearance/api";
import type { ThemePreview } from "@entities/appearance/context";
import { useAppearance, useAppearancePreview } from "@entities/appearance/use-appearance";
import { useAsyncResource } from "@shared/lib/use-async-resource";
import { EYEBROW_CLASS, GLASS_INNER_CARD_CLASS } from "@shared/ui/classes";
import { ColorPickerField } from "@shared/ui/ColorPickerField";
import { TextArea } from "@shared/ui/glass/Input";
import { IconButton } from "@shared/ui/IconButton";

// mirrors the backend's _CUSTOM_CSS_MAX_LENGTH
const CUSTOM_CSS_MAX_LENGTH = 20_000;

const THEME_COLORS = Object.keys(THEME_COLOR_DEFAULTS) as ThemeColor[];

const NOTHING_SERVED: ThemePreview = { colors: {}, css: "" };

interface ThemeState extends ThemePreview {
  /** off: kept for the owner, served to no one */
  enabled: boolean;
}

function samePreview(a: ThemePreview, b: ThemePreview): boolean {
  return a.css === b.css && THEME_COLORS.every((name) => (a.colors[name] ?? null) === (b.colors[name] ?? null));
}

function sameTheme(a: ThemeState, b: ThemeState): boolean {
  return a.enabled === b.enabled && samePreview(a, b);
}

// what the public appearance carries for this theme
function served(theme: ThemeState): ThemePreview {
  return theme.enabled ? { colors: theme.colors, css: theme.css } : NOTHING_SERVED;
}

function toThemeState(theme: AppearanceTheme): ThemeState {
  return { enabled: theme.theme_enabled, colors: theme.theme_colors, css: theme.custom_css ?? "" };
}

export interface ThemeDraft {
  /** null while loading, or without the right to see it */
  shown: ThemeState | null;
  isDefault: boolean;
  dirty: boolean;
  edit: (next: Partial<ThemeState>) => void;
  save: () => Promise<void>;
}

/** A target's theme colors and custom CSS; the dashboard's own are previewed live until saved. */
export function useThemeDraft(target: AppearanceTarget, canView: boolean): ThemeDraft {
  const active = target === "dashboard";
  const appearance = useAppearance();
  const { setPreviewTheme } = useAppearancePreview();
  const [state, , setData] = useAsyncResource<AppearanceTheme | null>((signal) =>
    canView ? getAppearanceTheme(target, signal) : Promise.resolve(null),
  );
  // null: untouched, the saved theme shows
  const [draft, setDraft] = useState<ThemeState | null>(null);

  const saved = useMemo(() => (state.kind === "ready" && state.data ? toThemeState(state.data) : null), [state]);
  const shown = draft ?? saved;

  // the dashboard's preview stays until its own appearance has reloaded too, so a save doesn't flash the old theme
  const caughtUp =
    !active ||
    (appearance.kind === "ready" &&
      draft !== null &&
      samePreview(served(draft), {
        colors: appearance.data.theme_colors ?? {},
        css: appearance.data.custom_css ?? "",
      }));
  useEffect(() => {
    if (draft && saved && sameTheme(draft, saved) && caughtUp) setDraft(null);
  }, [draft, saved, caughtUp]);

  useEffect(() => {
    if (active) setPreviewTheme(draft && served(draft));
  }, [active, draft, setPreviewTheme]);

  // AppearanceProvider outlives the form: leaving unsaved drops the preview
  useEffect(() => {
    if (!active) return;
    return () => setPreviewTheme(null);
  }, [active, setPreviewTheme]);

  return {
    shown,
    isDefault: !shown || (THEME_COLORS.every((name) => !shown.colors[name]) && shown.css === ""),
    dirty: draft !== null && saved !== null && !sameTheme(draft, saved),
    edit: (next) => shown && setDraft({ ...shown, ...next }),
    save: async () => {
      if (!draft) return;
      setData(
        await updateAppearanceTheme(target, {
          theme_enabled: draft.enabled,
          theme_colors: draft.colors,
          custom_css: draft.css,
        }),
      );
    },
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
