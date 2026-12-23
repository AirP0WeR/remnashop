import { DollarSign, RussianRuble, Star, type LucideIcon } from "lucide-react";

import { apiGet, apiPost } from "@shared/api/http";
import type { BadgeTone } from "@shared/ui/Badge";
import type { ApiSchema } from "@shared/api/schemas";
import { allValues } from "@shared/lib/all-values";

export type TransactionStatus = ApiSchema<"TransactionStatus">;
export type PurchaseType = ApiSchema<"PurchaseType">;
export type TransactionItem = ApiSchema<"TransactionResponse">;

export function hasDiscount(order: TransactionItem): boolean {
  return order.discount_percent > 0 || order.plan_discount_percent > 0;
}

// the plan's and the user's discounts are applied one after the other
export function totalDiscountPercent(order: TransactionItem): number {
  return Math.round(100 - ((100 - order.plan_discount_percent) * (100 - order.discount_percent)) / 100);
}

export const DEFAULT_PAGE_SIZE = 50;

export type TransactionListPage = ApiSchema<"TransactionPageResponse">;

export interface TransactionListFilters {
  status?: TransactionStatus;
  gatewayType?: string;
  purchaseType?: PurchaseType;
  createdFrom?: string;
  /** exclusive */
  createdTo?: string;
  search?: string;
  userId?: number;
  /** the summary only */
  subscriptionId?: number;
  /** paid, but no subscription recorded for it yet */
  unfulfilled?: boolean;
  /** the bank took the money back */
  chargeback?: boolean;
  /** keyset cursor: orders listed after this one (the list only) */
  beforeId?: number;
  page?: number;
  pageSize?: number;
}

export function listTransactions(
  filters: TransactionListFilters = {},
  signal?: AbortSignal,
): Promise<TransactionListPage> {
  const params = new URLSearchParams();
  if (filters.status) params.set("status", filters.status);
  if (filters.gatewayType) params.set("gateway_type", filters.gatewayType);
  if (filters.purchaseType) params.set("purchase_type", filters.purchaseType);
  if (filters.createdFrom) params.set("created_from", filters.createdFrom);
  if (filters.createdTo) params.set("created_to", filters.createdTo);
  if (filters.search) params.set("search", filters.search);
  if (filters.userId !== undefined) params.set("user_id", String(filters.userId));
  if (filters.unfulfilled) params.set("unfulfilled", "true");
  if (filters.chargeback) params.set("chargeback", "true");
  if (filters.beforeId !== undefined) params.set("before_id", String(filters.beforeId));
  params.set("page", String(filters.page ?? 1));
  params.set("page_size", String(filters.pageSize ?? DEFAULT_PAGE_SIZE));

  return apiGet<TransactionListPage>(`/transactions?${params.toString()}`, signal);
}

/** "Load more" over a live list: continues after the last row on screen, so new orders don't repeat it. */
export async function listTransactionsAfter(
  filters: Omit<TransactionListFilters, "beforeId" | "page">,
  loaded: TransactionItem[] = [],
  signal?: AbortSignal,
): Promise<TransactionListPage> {
  const page = await listTransactions({ ...filters, beforeId: loaded.at(-1)?.id }, signal);
  return { items: page.items, total: loaded.length + page.total };
}

export type TransactionSummary = ApiSchema<"TransactionSummaryResponse">;

export function getTransactionSummary(
  filters: Omit<TransactionListFilters, "page" | "pageSize"> = {},
  signal?: AbortSignal,
): Promise<TransactionSummary> {
  const params = new URLSearchParams();
  if (filters.status) params.set("status", filters.status);
  if (filters.gatewayType) params.set("gateway_type", filters.gatewayType);
  if (filters.purchaseType) params.set("purchase_type", filters.purchaseType);
  if (filters.createdFrom) params.set("created_from", filters.createdFrom);
  if (filters.createdTo) params.set("created_to", filters.createdTo);
  if (filters.search) params.set("search", filters.search);
  if (filters.userId !== undefined) params.set("user_id", String(filters.userId));
  if (filters.subscriptionId !== undefined) params.set("subscription_id", String(filters.subscriptionId));
  if (filters.unfulfilled) params.set("unfulfilled", "true");
  if (filters.chargeback) params.set("chargeback", "true");
  return apiGet<TransactionSummary>(`/transactions/summary?${params.toString()}`, signal);
}

export function getTransaction(transactionId: number, signal?: AbortSignal): Promise<TransactionItem> {
  return apiGet<TransactionItem>(`/transactions/${transactionId}`, signal);
}

/** FAILED/CANCELED become PAID; a PAID order without a subscription is redispatched. */
export function fulfillTransaction(transactionId: number): Promise<TransactionItem> {
  return apiPost<TransactionItem, Record<string, never>>(`/transactions/${transactionId}/actions/fulfill`, {});
}

export type RefundPreview = ApiSchema<"RefundPreviewResponse">;

export type RefundResult = ApiSchema<"RefundTransactionResponse">;

export function getRefundPreview(transactionId: number): Promise<RefundPreview> {
  return apiGet<RefundPreview>(`/transactions/${transactionId}/refund-preview`);
}

export function refundTransaction(transactionId: number, rollbackSubscription: boolean): Promise<RefundResult> {
  return apiPost<RefundResult, ApiSchema<"RefundTransactionRequest">>(
    `/transactions/${transactionId}/actions/refund`,
    { rollback_subscription: rollbackSubscription },
  );
}

export function canRefundTransaction(order: TransactionItem): boolean {
  const refundable = order.gateway_type === "TELEGRAM_STARS" || order.gateway_type === "YOOKASSA";
  return order.status === "PAID" && refundable && !order.is_test;
}

export function canFulfillTransaction(order: TransactionItem): boolean {
  if (order.status === "FAILED" || order.status === "CANCELED") return true;
  return order.status === "PAID" && order.fulfilled_subscription_id === null;
}

// a payment found only through its notification: no lookup by order
const NO_STATUS_CHECK_GATEWAYS: ReadonlySet<string> = new Set(["TELEGRAM_STARS", "YOOMONEY"]);

export function canCheckTransactionPayment(order: TransactionItem): boolean {
  const unpaid = order.status === "PENDING" || order.status === "FAILED" || order.status === "CANCELED";
  return unpaid && order.gateway_type !== null && !NO_STATUS_CHECK_GATEWAYS.has(order.gateway_type);
}

export type PaymentCheckResult = ApiSchema<"PaymentCheckResponse">;

export function checkTransactionPayment(transactionId: number): Promise<PaymentCheckResult> {
  return apiPost<PaymentCheckResult, Record<string, never>>(
    `/transactions/${transactionId}/actions/check-payment`,
    {},
  );
}

/** Gateway types that appear in at least one (non-test) order. */
export function listTransactionGateways(signal?: AbortSignal): Promise<string[]> {
  return apiGet<ApiSchema<"TransactionGatewayListResponse">>("/transactions/gateways", signal).then((response) => response.items);
}

export type UnratedAnchorCount = ApiSchema<"UnratedAnchorCountResponse">;

/** Migrated orders whose anchor amounts kept the nominal value: no rate at migration time. */
export function listUnratedAnchorAmounts(signal?: AbortSignal): Promise<UnratedAnchorCount[]> {
  return apiGet<ApiSchema<"UnratedAnchorCountListResponse">>("/transactions/unrated-anchor-amounts", signal).then(
    (response) => response.items,
  );
}

/** Converts them at the current rates; returns what is still left. */
export function rateUnratedAnchorAmounts(): Promise<UnratedAnchorCount[]> {
  return apiPost<ApiSchema<"UnratedAnchorCountListResponse">, Record<string, never>>(
    "/transactions/unrated-anchor-amounts/actions/rate",
    {},
  ).then((response) => response.items);
}

export const PURCHASE_TYPES = allValues<PurchaseType>()(["NEW", "RENEW", "CHANGE"]);

/** The status filter's "paid, not issued" choice; sent as `unfulfilled`, not as a status. */
export const UNFULFILLED_STATUS = "UNFULFILLED";

/** The status filter's "charged back" choice; sent as `chargeback`. */
export const CHARGEBACK_STATUS = "CHARGEBACK";

export const CURRENCY_ICON: Record<string, LucideIcon> = { USD: DollarSign, XTR: Star, RUB: RussianRuble };

export const PAYMENT_STATUS_BADGE_TONE: Record<TransactionStatus, BadgeTone> = {
  PAID: "success",
  PENDING: "warning",
  FAILED: "error",
  CANCELED: "neutral",
  REFUNDED: "accent",
};

export const PAYMENT_STATUS_DOT_CLASSNAME: Record<TransactionStatus, string> = {
  PAID: "bg-success",
  PENDING: "bg-warning",
  FAILED: "bg-error",
  CANCELED: "bg-muted-foreground",
  REFUNDED: "bg-primary",
};
