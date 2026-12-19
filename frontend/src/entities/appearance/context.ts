import { createContext } from "react";

import type { AppearanceSettings, BackgroundMode, ThemeColors } from "@entities/appearance/api";
import type { ShaderColors } from "@shared/lib/shader-palette";
import type { AsyncState } from "@shared/lib/use-async-resource";

export const AppearanceContext = createContext<AsyncState<AppearanceSettings> | null>(null);
export const AppearanceReloadContext = createContext<(() => void) | null>(null);

export interface ThemePreview {
  colors: ThemeColors;
  css: string;
}

export interface AppearancePreview {
  previewColor: string | null;
  setPreviewColor: (color: string | null) => void;
  previewShaderColors: ShaderColors | null;
  setPreviewShaderColors: (colors: ShaderColors | null) => void;
  previewBackgroundMode: BackgroundMode | null;
  setPreviewBackgroundMode: (mode: BackgroundMode | null) => void;
  previewSnowEnabled: boolean | null;
  setPreviewSnowEnabled: (enabled: boolean | null) => void;
  previewSnowDriftsEnabled: boolean | null;
  setPreviewSnowDriftsEnabled: (enabled: boolean | null) => void;
  previewTheme: ThemePreview | null;
  setPreviewTheme: (theme: ThemePreview | null) => void;
  setSavedCssHolds: (update: (holds: number) => number) => void;
}

// unsaved picks from the Appearance settings form; AppearanceContext holds only saved values
export const AppearancePreviewContext = createContext<AppearancePreview | null>(null);
