import { CalendarDays, CircleAlert, Pause, PowerOff } from "lucide-react";
import { Fragment } from "react";
import { useTranslation } from "react-i18next";

import type { SubscriptionListItem } from "@entities/subscriptions/api";
import { SubscriptionField } from "@features/subscription-edit/SubscriptionField";
import { formatDateTime } from "@shared/lib/relative-time";
import { DialogCard } from "@shared/ui/glass/DialogCard";

/** Why the subscription is off: the admin's pause in full, the other reasons with their start. */
export function SwitchOffCard({ subscription }: { subscription: SubscriptionListItem }) {
  const { t, i18n } = useTranslation();
  if (subscription.switch_offs.length === 0) return null;
  const isPausedOnly = subscription.switch_offs.every((off) => off.source === "ADMIN");

  return (
    <DialogCard title={t("subscriptions.switchOff.title")} icon={isPausedOnly ? Pause : PowerOff}>
      {subscription.switch_offs.map((off) =>
        off.source === "ADMIN" ? (
          <Fragment key={off.source}>
            <SubscriptionField
              icon={Pause}
              label={t("subscriptions.switchOff.pause")}
              value={
                off.until
                  ? t("subscriptions.switchOff.until", { date: formatDateTime(off.until, i18n.language) })
                  : t("subscriptions.switchOff.untilLifted")
              }
            />
            <SubscriptionField
              icon={CircleAlert}
              label={t("subscriptions.hold.reason")}
              value={off.reason && t(`subscriptions.hold.reasons.${off.reason}`)}
            />
            <SubscriptionField
              icon={CalendarDays}
              label={t("subscriptions.switchOff.placedAt")}
              value={formatDateTime(off.created_at, i18n.language)}
              mono
            />
            {off.comment && (
              <p className="whitespace-pre-wrap break-words px-2.5 pt-1 pb-1.5 text-sm text-foreground">{off.comment}</p>
            )}
          </Fragment>
        ) : (
          <SubscriptionField
            key={off.source}
            icon={PowerOff}
            label={t(`subscriptions.switchOff.${off.source}`)}
            value={formatDateTime(off.created_at, i18n.language)}
            mono
          />
        ),
      )}
    </DialogCard>
  );
}
