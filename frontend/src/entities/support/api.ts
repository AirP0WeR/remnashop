import { apiGet, apiPost } from "@shared/api/http";
import type { ApiSchema } from "@shared/api/schemas";

export const PAGE_SIZE = 20;
const base = "/support/tickets";

export function getTickets(page: number, signal: AbortSignal) {
  return apiGet<ApiSchema<"SupportTicketPageResponse">>(`${base}?page=${page}&page_size=${PAGE_SIZE}`, signal);
}

export function getConversation(id: number, page: number, signal: AbortSignal) {
  return apiGet<ApiSchema<"SupportConversationResponse">>(`${base}/${id}?page=${page}&page_size=${PAGE_SIZE}`, signal);
}

export function replyToTicket(id: number, body: string) {
  return apiPost<null, ApiSchema<"SupportReplyRequest">>(`${base}/${id}/messages`, { body });
}

export function closeTicket(id: number) {
  return apiPost<null, Record<string, never>>(`${base}/${id}/actions/close`, {});
}
