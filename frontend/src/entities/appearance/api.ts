import { apiDelete, apiGet, apiPatch, apiPost, apiPut, apiUpload, BASE_URL } from "@shared/api/http";
import type { ApiSchema } from "@shared/api/schemas";

export type AppearanceImageKind = ApiSchema<"AppearanceImageKind">;

export type AppearanceTarget = ApiSchema<"AppearanceTarget">;

export const DEFAULT_FAVICON_HREF = "/favicon.svg";

export type BackgroundMode = ApiSchema<"BackgroundMode">;

export type ThemeColor = ApiSchema<"ThemeColor">;

export type ThemeColors = Partial<Record<ThemeColor, string>>;

export type AppearanceSettings = Omit<ApiSchema<"AppearanceResponse">, "theme_colors"> & { theme_colors: ThemeColors };

// what the owner saved, served or not; the public AppearanceSettings carries it only while theme_enabled
export type AppearanceTheme = Omit<ApiSchema<"AppearanceThemeResponse">, "theme_colors"> & {
  theme_colors: ThemeColors;
};

export type UpdateAppearanceThemePayload = Omit<ApiSchema<"UpdateAppearanceThemeRequest">, "theme_colors"> & {
  theme_colors: ThemeColors;
};

// the --color-* values of app/styles.css's @theme, what an unset theme color shows
export const THEME_COLOR_DEFAULTS: Record<ThemeColor, string> = {
  foreground: "#e8ecfb",
  "muted-foreground": "#8b93b8",
  surface: "#393c47",
  popover: "#393c47",
  border: "#e8ecfb17",
  "glass-border": "#e8ecfb17",
  tint: "#ffffff",
  well: "#0000003d",
  success: "#00c758",
  warning: "#f99c00",
  error: "#fb2c36",
};

// shader_base: "" goes back to following the accent
export type UpdateAppearancePayload = ApiSchema<"UpdateAppearanceRequest">;

// public endpoint, the pre-login LoginPage reads it too
export function getAppearance(target: AppearanceTarget, signal?: AbortSignal): Promise<AppearanceSettings> {
  return apiGet<AppearanceSettings>(`/appearance/${target}`, signal);
}

export function updateAppearance(
  target: AppearanceTarget,
  payload: UpdateAppearancePayload,
): Promise<AppearanceSettings> {
  return apiPatch<AppearanceSettings, UpdateAppearancePayload>(`/settings/appearance/${target}`, payload);
}

export function getAppearanceTheme(target: AppearanceTarget, signal?: AbortSignal): Promise<AppearanceTheme> {
  return apiGet<AppearanceTheme>(`/settings/appearance/${target}/theme`, signal);
}

// replaces both whole: a color left out goes back to its default, "" removes the CSS
export function updateAppearanceTheme(
  target: AppearanceTarget,
  payload: UpdateAppearanceThemePayload,
): Promise<AppearanceTheme> {
  return apiPut<AppearanceTheme, UpdateAppearanceThemePayload>(`/settings/appearance/${target}/theme`, payload);
}

// Clears every field back to the default; updateAppearance skips undefined
// fields and can't. Images are separate: deleteAppearanceImage.
export function resetAppearanceSettings(target: AppearanceTarget): Promise<AppearanceSettings> {
  return apiPost<AppearanceSettings, Record<string, never>>(`/settings/appearance/${target}/actions/reset`, {});
}

// bumped on every upload/delete: the image URLs never change, so a replaced
// logo/favicon would keep coming from the browser cache
let imageVersion = Date.now();

export async function uploadAppearanceImage(
  target: AppearanceTarget,
  kind: AppearanceImageKind,
  file: File,
): Promise<AppearanceSettings> {
  const formData = new FormData();
  formData.append("file", file);
  const result = await apiUpload<AppearanceSettings>(`/settings/appearance/${target}/images/${kind}`, formData);
  imageVersion = Date.now();
  return result;
}

export async function deleteAppearanceImage(
  target: AppearanceTarget,
  kind: AppearanceImageKind,
): Promise<AppearanceSettings> {
  const result = await apiDelete<AppearanceSettings>(`/settings/appearance/${target}/images/${kind}`);
  imageVersion = Date.now();
  return result;
}

// public image endpoints: unlike banners no Authorization header, so a plain
// <img src> works
export function appearanceImageUrl(target: AppearanceTarget, kind: AppearanceImageKind): string {
  return `${BASE_URL}/appearance/${target}/${kind.replace("_", "-")}?v=${imageVersion}`;
}
