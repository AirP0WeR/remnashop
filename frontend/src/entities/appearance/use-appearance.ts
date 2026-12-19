import { useContext, useEffect, useMemo } from "react";

import type { AppearanceSettings, BackgroundMode } from "@entities/appearance/api";
import { useShaderMuted } from "@shared/lib/shader-mute";
import type { ShaderColors } from "@shared/lib/shader-palette";
import type { AsyncState } from "@shared/lib/use-async-resource";

import { AppearanceContext, AppearancePreviewContext, AppearanceReloadContext, type AppearancePreview } from "./context";

export const DEFAULT_BRAND_NAME = "Remnashop";

export function useAppearance(): AsyncState<AppearanceSettings> {
  const state = useContext(AppearanceContext);
  if (state === null) {
    throw new Error("useAppearance must be used within an AppearanceProvider");
  }
  return state;
}

export function useReloadAppearance(): () => void {
  const reload = useContext(AppearanceReloadContext);
  if (reload === null) {
    throw new Error("useReloadAppearance must be used within an AppearanceProvider");
  }
  return reload;
}

export function useBrandName(): string {
  const state = useAppearance();
  return state.kind === "ready" ? (state.data.brand_name ?? DEFAULT_BRAND_NAME) : DEFAULT_BRAND_NAME;
}

export function useAppearancePreview(): AppearancePreview {
  const value = useContext(AppearancePreviewContext);
  if (value === null) {
    throw new Error("useAppearancePreview must be used within an AppearanceProvider");
  }
  return value;
}

/** While mounted, the saved custom CSS stays off: a broken one can't hide the page that fixes it. */
export function useWithoutSavedCustomCss(): void {
  const { setSavedCssHolds } = useAppearancePreview();
  useEffect(() => {
    setSavedCssHolds((holds) => holds + 1);
    return () => setSavedCssHolds((holds) => holds - 1);
  }, [setSavedCssHolds]);
}

// The live preview if any, otherwise the saved value: what anything painting the accent reads.
export function useEffectiveAccentColor(): string | null {
  const state = useAppearance();
  const { previewColor } = useAppearancePreview();
  return previewColor ?? (state.kind === "ready" ? state.data.primary_color : null);
}

// the live preview if any, otherwise the saved colors; nothing saved follows the accent
export function useEffectiveShaderColors(): ShaderColors {
  const state = useAppearance();
  const { previewShaderColors } = useAppearancePreview();
  const saved = state.kind === "ready" ? state.data : null;
  const base = saved?.shader_base ?? null;
  // by value, so effects keyed on the result don't rerun every render
  const tonesKey = JSON.stringify(saved?.shader_tones ?? null);
  const savedColors = useMemo<ShaderColors>(() => ({ base, tones: JSON.parse(tonesKey) }), [base, tonesKey]);
  return previewShaderColors ?? savedColors;
}

// animated while loading, as on the backend; the per-viewer mute stills an animated one
export function useEffectiveBackgroundMode(): BackgroundMode {
  const state = useAppearance();
  const { previewBackgroundMode } = useAppearancePreview();
  const muted = useShaderMuted();
  const mode = previewBackgroundMode ?? (state.kind === "ready" ? state.data.background_mode : "ANIMATED");
  return muted && mode === "ANIMATED" ? "STATIC" : mode;
}

// off while loading, as on the backend
export function useEffectiveSnowEnabled(): boolean {
  const state = useAppearance();
  const { previewSnowEnabled } = useAppearancePreview();
  return previewSnowEnabled ?? (state.kind === "ready" ? state.data.snow_enabled : false);
}

export function useEffectiveSnowDriftsEnabled(): boolean {
  const state = useAppearance();
  const { previewSnowDriftsEnabled } = useAppearancePreview();
  return previewSnowDriftsEnabled ?? (state.kind === "ready" ? state.data.snow_drifts_enabled : false);
}
