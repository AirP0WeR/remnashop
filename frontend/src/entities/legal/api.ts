import { apiDelete, apiGet, apiPatch, apiPut } from "@shared/api/http";
import type { ApiSchema } from "@shared/api/schemas";
import { allValues } from "@shared/lib/all-values";

export type LegalKind = ApiSchema<"LegalDocumentKind">;
export type LegalChannel = ApiSchema<"PurchaseChannel">;

export type LegalText = ApiSchema<"LegalTextResponse">;

export type LegalDocument = ApiSchema<"LegalDocumentItemResponse">;

type LegalDocumentFlags = Omit<LegalDocument, "texts" | "templates">;

export type LegalDocumentsResponse = ApiSchema<"LegalDocumentsResponse">;

export const LEGAL_KINDS = allValues<LegalKind>()([
  "OFFER",
  "USER_AGREEMENT",
  "PRIVACY_POLICY",
  "PERSONAL_DATA_CONSENT",
  "RECURRING_TERMS",
]);

export function listLegalDocuments(signal?: AbortSignal): Promise<LegalDocumentsResponse> {
  return apiGet<LegalDocumentsResponse>("/legal-documents", signal);
}

export function updateLegalDocument(
  kind: LegalKind,
  payload: ApiSchema<"UpdateLegalDocumentRequest">,
): Promise<LegalDocumentFlags> {
  return apiPatch<ApiSchema<"LegalDocumentResponse">, ApiSchema<"UpdateLegalDocumentRequest">>(`/legal-documents/${kind}`, payload);
}

function textPath(kind: LegalKind, locale: string, channel: LegalChannel | null): string {
  return `/legal-documents/${kind}/${locale}${channel ? `?channel=${channel}` : ""}`;
}

export function setLegalText(
  kind: LegalKind,
  locale: string,
  channel: LegalChannel | null,
  payload: ApiSchema<"LegalTextRequest">,
): Promise<LegalText> {
  return apiPut<LegalText, ApiSchema<"LegalTextRequest">>(textPath(kind, locale, channel), payload);
}

export function removeLegalText(kind: LegalKind, locale: string, channel: LegalChannel | null): Promise<null> {
  return apiDelete<null>(textPath(kind, locale, channel));
}

export function listUserLegalAcceptances(
  userId: number,
  signal?: AbortSignal,
): Promise<ApiSchema<"LegalAcceptancesResponse">> {
  return apiGet<ApiSchema<"LegalAcceptancesResponse">>(`/users/${userId}/legal-acceptances`, signal);
}
