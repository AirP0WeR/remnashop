import { Code, RotateCcw } from "lucide-react";
import { useEffect, useMemo, useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";
import type { ParseKeys } from "i18next";

import {
  THEME_COLOR_DEFAULTS,
  type ThemeColor,
  type ThemeColors,
  updateAppearanceTheme,
} from "@entities/appearance/api";
import type { ThemePreview } from "@entities/appearance/context";
import { useAppearance, useAppearancePreview, useReloadAppearance } from "@entities/appearance/use-appearance";
import { getErrorMessage } from "@shared/api/http";
import { toast } from "@shared/lib/toast";
import { Button } from "@shared/ui/Button";
import { GLASS_INNER_CARD_CLASS, EYEBROW_CLASS } from "@shared/ui/classes";
import { ColorPickerField } from "@shared/ui/ColorPickerField";
import { TextArea } from "@shared/ui/glass/Input";
import { Section } from "@shared/ui/glass/Section";
import { IconButton } from "@shared/ui/IconButton";
import { SaveFooter } from "@shared/ui/SaveFooter";

// mirrors the backend's _CUSTOM_CSS_MAX_LENGTH
const CUSTOM_CSS_MAX_LENGTH = 20_000;

const THEME_COLORS = Object.keys(THEME_COLOR_DEFAULTS) as ThemeColor[];

function sameTheme(a: ThemePreview, b: ThemePreview): boolean {
  return (
    a.css === b.css &&
    THEME_COLORS.every((name) => (a.colors[name] ?? null) === (b.colors[name] ?? null))
  );
}

/** Theme color overrides and custom CSS of the dashboard, previewed live until saved. */
export function ThemeSettingsCard() {
  const { t, i18n } = useTranslation();
  const state = useAppearance();
  const reloadAppearance = useReloadAppearance();
  const { setPreviewTheme } = useAppearancePreview();
  // null: untouched, the saved theme shows
  const [draft, setDraft] = useState<ThemePreview | null>(null);
  const [isSaving, setIsSaving] = useState(false);

  const saved = useMemo<ThemePreview | null>(
    () => (state.kind === "ready" ? { colors: state.data.theme_colors, css: state.data.custom_css ?? "" } : null),
    [state],
  );
  const shown = draft ?? saved;
  const dirty = draft !== null && saved !== null && !sameTheme(draft, saved);

  // a draft stays until the saved theme catches up with it, so a save doesn't flash the old one
  useEffect(() => {
    if (draft && saved && sameTheme(draft, saved)) setDraft(null);
  }, [draft, saved]);

  useEffect(() => {
    setPreviewTheme(draft);
  }, [draft, setPreviewTheme]);

  // AppearanceProvider outlives this card: leaving unsaved drops the preview
  useEffect(() => () => setPreviewTheme(null), [setPreviewTheme]);

  if (!shown) return null;

  const edit = (next: Partial<ThemePreview>) => setDraft({ ...shown, ...next });

  const setColor = (name: ThemeColor, value: string | null) => {
    const colors: ThemeColors = { ...shown.colors };
    if (value === null) delete colors[name];
    else colors[name] = value;
    edit({ colors });
  };

  const handleSave = async (event: FormEvent) => {
    event.preventDefault();
    if (!draft) return;
    setIsSaving(true);
    try {
      await updateAppearanceTheme("dashboard", { theme_colors: draft.colors, custom_css: draft.css });
      reloadAppearance();
      toast.success(t("settings.appearance.saveSuccess"));
    } catch (err) {
      toast.error(getErrorMessage(err, t("settings.appearance.saveError")));
    } finally {
      setIsSaving(false);
    }
  };

  const isDefault = THEME_COLORS.every((name) => !shown.colors[name]) && shown.css === "";

  return (
    <form onSubmit={(event) => void handleSave(event)}>
      <Section
        icon={Code}
        title={t("settings.appearance.theme.title")}
        description={t("settings.appearance.theme.description")}
        footer={
          <SaveFooter
            dirty={dirty}
            saving={isSaving}
            beside={
              <Button variant="glass" type="button" disabled={isDefault} onClick={() => edit({ colors: {}, css: "" })}>
                {t("settings.appearance.theme.resetAll")}
              </Button>
            }
          />
        }
      >
        <div className="mt-4 grid gap-3 lg:grid-cols-2">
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
            <p className="text-xs text-muted-foreground">{t("settings.appearance.theme.cssHint")}</p>
          </div>
        </div>
      </Section>
    </form>
  );
}
