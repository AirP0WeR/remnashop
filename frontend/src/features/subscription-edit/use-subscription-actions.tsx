import { CirclePlay, Link2, Pause, RefreshCw, RotateCcw } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import {
  type SubscriptionListItem,
  enableSubscription,
  liftSubscriptionHold,
  reissueSubscriptionLink,
  resetSubscriptionTraffic,
} from "@entities/subscriptions/api";
import { useAccountPermissions } from "@entities/user/use-current-user";
import { PanelSyncDialog } from "@features/subscription-edit/PanelSyncDialog";
import { SubscriptionHoldDialog } from "@features/subscription-edit/SubscriptionHoldDialog";
import { getErrorMessage } from "@shared/api/http";
import { toast } from "@shared/lib/toast";
import type { ActionMenuItem } from "@shared/ui/ActionMenu";
import { ConfirmDialog } from "@shared/ui/ConfirmDialog";

export function useSubscriptionActions(
  subscription: SubscriptionListItem,
  apply: (updated: SubscriptionListItem) => void,
) {
  const { t } = useTranslation();
  const permissions = useAccountPermissions(subscription.user_id);
  const [isConfirmingReissue, setIsConfirmingReissue] = useState(false);
  const [isSyncingWithPanel, setIsSyncingWithPanel] = useState(false);
  const [isHolding, setIsHolding] = useState(false);
  const [isConfirmingEnable, setIsConfirmingEnable] = useState(false);

  const run = async (action: () => Promise<SubscriptionListItem>, done: string) => {
    try {
      apply(await action());
      toast.success(done);
    } catch (err) {
      toast.error(getErrorMessage(err, t("subscriptions.actions.error")));
    }
  };

  const items: ActionMenuItem[] = [];
  if (subscription.status !== "DELETED") {
    const isHeld = subscription.switch_offs.some((off) => off.source === "ADMIN");
    if (isHeld && permissions.includes("SUBSCRIPTIONS_HOLD_LIFT")) {
      items.push({
        label: t("subscriptions.actions.lift"),
        icon: CirclePlay,
        onClick: () => void run(() => liftSubscriptionHold(subscription.id), t("subscriptions.actions.lifted")),
      });
    }
    if (permissions.includes("SUBSCRIPTIONS_HOLD_PLACE")) {
      items.push({ label: t(isHeld ? "subscriptions.actions.changeHold" : "subscriptions.actions.hold"), icon: Pause, onClick: () => setIsHolding(true) });
    }
    // the pause is lifted on its own; enabling is for what the shop switched off
    const isOffByShop =
      subscription.switch_offs.some((off) => off.source !== "ADMIN") ||
      (subscription.status === "DISABLED" && subscription.switch_offs.length === 0);
    if (isOffByShop && permissions.includes("SUBSCRIPTIONS_STATUS_MANAGE")) {
      items.push({ label: t("subscriptions.actions.enable"), icon: CirclePlay, onClick: () => setIsConfirmingEnable(true) });
    }
    if (permissions.includes("SUBSCRIPTIONS_TRAFFIC_RESET")) {
      items.push({
        label: t("subscriptions.actions.resetTraffic"),
        icon: RotateCcw,
        onClick: () => void run(() => resetSubscriptionTraffic(subscription.id), t("subscriptions.actions.trafficReset")),
      });
    }
    if (
      permissions.includes("SUBSCRIPTIONS_PANEL_DIFF_VIEW") &&
      (permissions.includes("SUBSCRIPTIONS_PULL_FROM_PANEL") || permissions.includes("SUBSCRIPTIONS_PUSH_TO_PANEL"))
    ) {
      items.push({
        label: t("subscriptions.panelSync.menuItem"),
        icon: RefreshCw,
        onClick: () => setIsSyncingWithPanel(true),
      });
    }
    if (permissions.includes("SUBSCRIPTIONS_LINK_REISSUE")) {
      items.push({
        label: t("subscriptions.actions.reissue"),
        icon: Link2,
        variant: "danger",
        separatorBefore: items.length > 0,
        onClick: () => setIsConfirmingReissue(true),
      });
    }
  }

  const confirm = isConfirmingReissue ? (
    <ConfirmDialog
      title={t("subscriptions.actions.reissueConfirmTitle")}
      message={t("subscriptions.actions.reissueConfirm")}
      confirmLabel={t("subscriptions.actions.reissue")}
      cancelLabel={t("common.cancel")}
      danger
      onConfirm={() => {
        setIsConfirmingReissue(false);
        void run(() => reissueSubscriptionLink(subscription.id), t("subscriptions.actions.reissued"));
      }}
      onCancel={() => setIsConfirmingReissue(false)}
    />
  ) : null;

  const enableConfirm = isConfirmingEnable ? (
    <ConfirmDialog
      title={t("subscriptions.actions.enable")}
      message={
        subscription.switch_offs.length > 0
          ? t("subscriptions.actions.enableConfirmReasons", {
              reasons: subscription.switch_offs
                .map((off) => t(off.source === "ADMIN" ? "subscriptions.switchOff.pause" : `subscriptions.switchOff.${off.source}`))
                .join(", "),
            })
          : t("subscriptions.actions.enableConfirm")
      }
      confirmLabel={t("subscriptions.actions.enable")}
      cancelLabel={t("common.cancel")}
      onConfirm={() => {
        setIsConfirmingEnable(false);
        void run(() => enableSubscription(subscription.id), t("subscriptions.actions.enabled"));
      }}
      onCancel={() => setIsConfirmingEnable(false)}
    />
  ) : null;

  const panelSync = isSyncingWithPanel ? (
    <PanelSyncDialog
      subscription={subscription}
      onApplied={apply}
      onClose={() => setIsSyncingWithPanel(false)}
    />
  ) : null;

  const hold = isHolding ? (
    <SubscriptionHoldDialog subscription={subscription} onChanged={apply} onClose={() => setIsHolding(false)} />
  ) : null;

  return {
    items,
    confirm: (
      <>
        {confirm}
        {enableConfirm}
        {panelSync}
        {hold}
      </>
    ),
  };
}
