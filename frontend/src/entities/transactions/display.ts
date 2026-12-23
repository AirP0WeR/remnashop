import type { ParseKeys, TFunction } from "i18next";

import { PAYMENT_STATUS_BADGE_TONE, type TransactionItem } from "@entities/transactions/api";
import type { BadgeTone } from "@shared/ui/Badge";

/** A free order went through no gateway: null, or the one an old-version row names. */
export function transactionGatewayLabel(gatewayType: string | null, t: TFunction): string {
  return gatewayType ? t(`settings.gateways.types.${gatewayType}` as ParseKeys) : t("transactions.free");
}

/** A chargeback is a refund to the backend, but not to the admin. */
export function transactionStatusLabel(order: TransactionItem, t: TFunction): string {
  return order.chargeback_at ? t("transactions.chargeback") : t(`transactions.status.${order.status}`);
}

export function transactionStatusTone(order: TransactionItem): BadgeTone {
  return order.chargeback_at ? "error" : PAYMENT_STATUS_BADGE_TONE[order.status];
}
