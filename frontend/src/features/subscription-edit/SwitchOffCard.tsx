import { Pause } from "lucide-react";
import { useTranslation } from "react-i18next";

import type { SubscriptionListItem } from "@entities/subscriptions/api";
import { formatDateTime, formatRelative } from "@shared/lib/relative-time";
import { EYEBROW_CLASS } from "@shared/ui/classes";

type SwitchOff = SubscriptionListItem["switch_offs"][number];
type SystemSource = Exclude<SwitchOff["source"], "ADMIN">;

const SOURCE_DOT_CLASS: Record<SystemSource, string> = {
  EXPIRY: "bg-warning",
  CHANNEL: "bg-warning",
  BLACKLIST: "bg-error",
  PANEL: "bg-muted-foreground",
};

/** Why the subscription is off: the admin's pause up top, the other reasons as rows with their start. */
export function SwitchOffCard({ subscription }: { subscription: SubscriptionListItem }) {
  const { t, i18n } = useTranslation();
  if (subscription.switch_offs.length === 0) return null;
  const pause = subscription.switch_offs.find((off) => off.source === "ADMIN");
  const others = subscription.switch_offs.filter(
    (off): off is SwitchOff & { source: SystemSource } => off.source !== "ADMIN",
  );
  const placedAt = (off: SwitchOff) => (
    <span className="ml-auto shrink-0 text-xs tabular-nums text-muted-foreground">
      {formatDateTime(off.created_at, i18n.language)}
    </span>
  );

  return (
    <div
      className={`flex flex-col gap-3 rounded-xl border p-3.5 ${
        pause ? "border-violet-400/20 bg-violet-400/[0.06]" : "border-white/[0.08] bg-white/[0.03]"
      }`}
    >
      {pause && (
        <div className="flex flex-col gap-1">
          <div className="flex items-center gap-2">
            <Pause className="size-4 shrink-0 text-violet-300" />
            <span className="min-w-0 truncate text-base font-semibold">
              {[t("subscriptions.switchOff.pause"), pause.reason && t(`subscriptions.hold.reasons.${pause.reason}`)]
                .filter(Boolean)
                .join(" · ")}
            </span>
            {placedAt(pause)}
          </div>
          <p className="text-sm text-muted-foreground">
            {[
              pause.until
                ? `${t("subscriptions.switchOff.until", { date: formatDateTime(pause.until, i18n.language) })} · ${formatRelative(pause.until, i18n.language)}`
                : t("subscriptions.switchOff.noEnd"),
              pause.return_days && t("subscriptions.switchOff.returnDays"),
            ]
              .filter(Boolean)
              .join(" · ")}
          </p>
          {pause.comment && (
            <p className="mt-1.5 whitespace-pre-wrap break-words rounded-r-lg border-l-2 border-violet-400/40 bg-white/[0.03] px-2.5 py-1.5 text-sm">
              {pause.comment}
            </p>
          )}
        </div>
      )}
      {others.length > 0 && (
        <div className="flex flex-col gap-2">
          {pause && <span className={EYEBROW_CLASS}>{t("subscriptions.switchOff.alsoHolding")}</span>}
          {others.map((off) => (
            <div key={off.source} className="flex items-center gap-2">
              <span className={`size-2 shrink-0 rounded-full ${SOURCE_DOT_CLASS[off.source]}`} />
              <span className="min-w-0 truncate text-sm font-medium">{t(`subscriptions.switchOff.${off.source}`)}</span>
              {placedAt(off)}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
