import { apiDelete, apiGet, apiPost } from "@shared/api/http";
import type { ApiSchema } from "@shared/api/schemas";
import type { SupportedLanguage } from "@shared/i18n";

export type StaffIdentities = ApiSchema<"StaffIdentitiesResponse">;
export type StaffIdentity = ApiSchema<"StaffIdentityResponse">;
export type TelegramLinkRequest = ApiSchema<"LinkDeeplinkResponse">;
export type TelegramLinkCheck = ApiSchema<"LinkTelegramCheckResponse">;

/** The caller's bot, email, Google and Yandex: linked ones and those set up to be linked. */
export function getStaffIdentities(signal?: AbortSignal): Promise<StaffIdentities> {
  return apiGet<StaffIdentities>("/auth/identities", signal);
}

export function requestTelegramLink(): Promise<TelegramLinkRequest> {
  return apiPost<TelegramLinkRequest, Record<string, never>>("/auth/identities/telegram/deeplink", {});
}

export function checkTelegramLink(token: string): Promise<TelegramLinkCheck> {
  return apiPost<TelegramLinkCheck, ApiSchema<"LinkTelegramCheckRequest">>("/auth/identities/telegram/actions/check", { token });
}

export function sendEmailLinkCode(email: string, locale: SupportedLanguage): Promise<null> {
  return apiPost<null, ApiSchema<"LinkEmailCodeRequest">>("/auth/identities/email/code", { email, locale });
}

export function verifyEmailLinkCode(email: string, code: string): Promise<ApiSchema<"LinkResultResponse">> {
  return apiPost<ApiSchema<"LinkResultResponse">, ApiSchema<"LinkEmailVerifyRequest">>("/auth/identities/email/verify", { email, code });
}

export function unlinkEmail(): Promise<void> {
  return apiDelete<void>("/auth/identities/email");
}
