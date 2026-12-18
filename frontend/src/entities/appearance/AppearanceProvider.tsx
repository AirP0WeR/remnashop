import { useEffect, useMemo, useState, type ReactNode } from "react";

import {
  type AppearanceSettings,
  type BackgroundMode,
  appearanceImageUrl,
  DEFAULT_FAVICON_HREF,
  getAppearance,
  THEME_COLOR_DEFAULTS,
  type ThemeColor,
  type ThemeColors,
} from "@entities/appearance/api";
import { deriveTheme } from "@shared/lib/color";
import { readStorage, writeStorage } from "@shared/lib/safe-storage";
import type { ShaderColors } from "@shared/lib/shader-palette";
import { type AsyncState, useAsyncResource } from "@shared/lib/use-async-resource";

import { AppearanceContext, AppearancePreviewContext, AppearanceReloadContext, type ThemePreview } from "./context";

const NO_THEME_COLORS: ThemeColors = {};
// the last appearance seen: a reload paints the shop's colors and theme before the request answers
const STORAGE_KEY = "remnashop_appearance";

function storedAppearance(): AppearanceSettings | null {
  const raw = readStorage(STORAGE_KEY);
  if (!raw) return null;
  try {
    return JSON.parse(raw) as AppearanceSettings;
  } catch {
    return null;
  }
}
const CUSTOM_CSS_ELEMENT_ID = "custom-css";

const THEME_CSS_PROPERTIES = [
  "--color-primary",
  "--color-primary-foreground",
  "--color-primary-hover",
  "--color-accent",
  "--color-accent-foreground",
] as const;

// inline styles beat styles.css's @theme defaults, so a revert has to remove them
function applyTheme(primaryColor: string | null) {
  const root = document.documentElement.style;
  if (!primaryColor) {
    for (const property of THEME_CSS_PROPERTIES) root.removeProperty(property);
    return;
  }

  const theme = deriveTheme(primaryColor);
  root.setProperty("--color-primary", theme.primary);
  root.setProperty("--color-primary-foreground", theme.primaryForeground);
  root.setProperty("--color-primary-hover", theme.primaryHover);
  root.setProperty("--color-accent", theme.accent);
  root.setProperty("--color-accent-foreground", theme.accentForeground);
}

function applyThemeColors(colors: ThemeColors) {
  const root = document.documentElement.style;
  for (const name of Object.keys(THEME_COLOR_DEFAULTS) as ThemeColor[]) {
    const value = colors[name];
    if (value) root.setProperty(`--color-${name}`, value);
    else root.removeProperty(`--color-${name}`);
  }
}

// last in <head>, so it overrides every stylesheet the build ships; textContent keeps it CSS only
function applyCustomCss(css: string) {
  let style = document.getElementById(CUSTOM_CSS_ELEMENT_ID);
  if (!css) {
    style?.remove();
    return;
  }
  if (!style) {
    style = document.createElement("style");
    style.id = CUSTOM_CSS_ELEMENT_ID;
  }
  style.textContent = css;
  document.head.append(style);
}

// Fill baked into public/favicon.svg. A tab icon is its own document that
// --color-primary can't reach, so the SVG itself is rewritten.
const DEFAULT_FAVICON_COLOR = "#22D3EE";
let defaultFaviconSvg: Promise<string> | null = null;

async function defaultFaviconHref(color: string | null): Promise<string> {
  if (!color) return DEFAULT_FAVICON_HREF;
  defaultFaviconSvg ??= fetch(DEFAULT_FAVICON_HREF).then((response) => response.text());
  const svg = (await defaultFaviconSvg).replaceAll(DEFAULT_FAVICON_COLOR, color);
  return `data:image/svg+xml,${encodeURIComponent(svg)}`;
}

export function AppearanceProvider({ children }: { children: ReactNode }) {
  const [fetched, reload] = useAsyncResource((signal) => getAppearance("dashboard", signal), {
    onSuccess: (data) => writeStorage(STORAGE_KEY, JSON.stringify(data)),
  });
  const [stored] = useState(storedAppearance);
  const state = useMemo<AsyncState<AppearanceSettings>>(
    () => (fetched.kind === "ready" || !stored ? fetched : { kind: "ready", data: stored }),
    [fetched, stored],
  );
  // the sign-in and appearance pages skip the saved CSS: a broken one can't lock the owner out
  const [savedCssHolds, setSavedCssHolds] = useState(0);
  // unsaved picks from the Appearance settings form; null falls back to the fetched value
  const [previewColor, setPreviewColor] = useState<string | null>(null);
  const effectiveColor = previewColor ?? (state.kind === "ready" ? state.data.primary_color : null);
  const [previewShaderColors, setPreviewShaderColors] = useState<ShaderColors | null>(null);
  const [previewBackgroundMode, setPreviewBackgroundMode] = useState<BackgroundMode | null>(null);
  const [previewSnowEnabled, setPreviewSnowEnabled] = useState<boolean | null>(null);
  const [previewSnowDriftsEnabled, setPreviewSnowDriftsEnabled] = useState<boolean | null>(null);
  const [previewTheme, setPreviewTheme] = useState<ThemePreview | null>(null);
  const savedData = state.kind === "ready" ? state.data : null;
  const themeColors = previewTheme?.colors ?? savedData?.theme_colors ?? NO_THEME_COLORS;
  const customCss = previewTheme?.css ?? (savedCssHolds > 0 ? "" : (savedData?.custom_css ?? ""));

  useEffect(() => {
    applyTheme(effectiveColor);
  }, [effectiveColor]);

  useEffect(() => {
    applyThemeColors(themeColors);
  }, [themeColors]);

  useEffect(() => {
    applyCustomCss(customCss);
  }, [customCss]);

  useEffect(() => {
    if (state.kind !== "ready") return;
    const link = document.querySelector<HTMLLinkElement>('link[rel="icon"]');
    if (!link) return;
    if (state.data.has_favicon) {
      link.href = appearanceImageUrl("dashboard", "favicon");
      return;
    }
    // guards against a slower earlier color resolving after a newer one
    let isStale = false;
    defaultFaviconHref(effectiveColor)
      .then((href) => {
        if (!isStale) link.href = href;
      })
      .catch(() => {
        defaultFaviconSvg = null;
      });
    return () => {
      isStale = true;
    };
  }, [state, effectiveColor]);

  return (
    <AppearanceContext.Provider value={state}>
      <AppearanceReloadContext.Provider value={reload}>
        <AppearancePreviewContext.Provider
          value={{
            previewColor,
            setPreviewColor,
            previewShaderColors,
            setPreviewShaderColors,
            previewBackgroundMode,
            setPreviewBackgroundMode,
            previewSnowEnabled,
            setPreviewSnowEnabled,
            previewSnowDriftsEnabled,
            setPreviewSnowDriftsEnabled,
            previewTheme,
            setPreviewTheme,
            setSavedCssHolds,
          }}
        >
          {children}
        </AppearancePreviewContext.Provider>
      </AppearanceReloadContext.Provider>
    </AppearanceContext.Provider>
  );
}
