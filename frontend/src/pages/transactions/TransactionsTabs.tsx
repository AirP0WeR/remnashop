import { Receipt, Repeat } from "lucide-react";
import { useTranslation } from "react-i18next";

import { getRecurringPaymentSummary } from "@entities/transactions/recurring-api";
import { usePermissions } from "@entities/user/use-current-user";
import { useAsyncResource } from "@shared/lib/use-async-resource";
import { TabBar } from "@shared/ui/glass/TabBar";

type TransactionsTab = "orders" | "recurring";

const TABS = [
  { key: "orders", to: "/dashboard/transactions", icon: Receipt },
  { key: "recurring", to: "/dashboard/transactions/recurring", icon: Repeat },
] as const;

/** Orders | auto-renewals: shown to someone who may open both, while auto-renewal is on or has rows. */
export function TransactionsTabs({ active }: { active: TransactionsTab }) {
  const { t } = useTranslation();
  const permissions = usePermissions();
  const canOpenBoth = permissions.includes("TRANSACTIONS_VIEW") && permissions.includes("TRANSACTIONS_RECURRING_VIEW");
  const canViewSummary = permissions.includes("TRANSACTIONS_RECURRING_VIEW");
  const [summary] = useAsyncResource(
    (signal) => (canOpenBoth && canViewSummary ? getRecurringPaymentSummary(signal) : Promise.resolve(null)),
    { deps: [canOpenBoth, canViewSummary] },
  );
  if (!canOpenBoth || summary.kind !== "ready") return null;
  // without the summary there is nothing to judge by, so the tab stays
  if (summary.data && !summary.data.is_enabled && summary.data.total === 0) return null;
  return (
    <div className="min-w-0 shrink-0 max-md:basis-full">
      <TabBar
        items={TABS.map((tab) => ({ ...tab, label: t(`transactions.tabs.${tab.key}`), isActive: tab.key === active }))}
        stretchOnPhone
      />
    </div>
  );
}
