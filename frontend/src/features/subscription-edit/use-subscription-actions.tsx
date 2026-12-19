import { CirclePlay, Link2, Pause, QrCode, RefreshCw, RotateCcw } from "lucide-react";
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
import { SubscriptionQrDialog } from "@features/subscription-edit/SubscriptionQrDialog";
import { getErrorMessage } from "@shared/api/http";
import { toast } from "@shared/lib/toast";
import type { ActionMenuItem } from "@shared/ui/ActionMenu";
import { ConfirmDialog } from "@shared/ui/ConfirmDialog";

export function useSubscriptionActions(
  subscription: SubscriptionListItem,
  apply: (updated: SubscriptionListItem) => void,
) {
  const { t, i18n } = useTranslation();
  const permissions = useAccountPermissions(subscription.user_id);
  const [isConfirmingReissue, setIsConfirmingReissue] = useState(false);
  const [isSyncingWithPanel, setIsSyncingWithPanel] = useState(false);
  const [isHolding, setIsHolding] = useState(false);
  const [isConfirmingResume, setIsConfirmingResume] = useState(false);
  const [isShowingQr, setIsShowingQr] = useState(false);

  const run = async (action: () => Promise<SubscriptionListItem>, done: string) => {
    try {
      apply(await action());
      toast.success(done);
    } catch (err) {
      toast.error(getErrorMessage(err, t("subscriptions.actions.error")));
    }
  };

  // "on expiry and by the blacklist": what stops it besides the pause
  const stopsBesidesPause = (target: SubscriptionListItem) =>
    new Intl.ListFormat(i18n.language, { type: "conjunction" }).format(
      target.switch_offs.flatMap((off) => (off.source === "ADMIN" ? [] : [t(`subscriptions.actions.stopBy.${off.source}`)])),
    );

  const liftPause = async () => {
    try {
      const updated = await liftSubscriptionHold(subscription.id);
      apply(updated);
      if (updated.switch_offs.length > 0) {
        toast.success(t("subscriptions.actions.liftedStillOff", { reasons: stopsBesidesPause(updated) }));
      } else {
        toast.success(t("subscriptions.actions.resumed"));
      }
    } catch (err) {
      toast.error(getErrorMessage(err, t("subscriptions.actions.error")));
    }
  };

  const items: ActionMenuItem[] = [];
  if (subscription.status !== "DELETED") {
    items.push({ label: t("subscriptions.actions.showQr"), icon: QrCode, onClick: () => setIsShowingQr(true) });
    const isHeld = subscription.switch_offs.some((off) => off.source === "ADMIN");
    const isOffByShop =
      subscription.switch_offs.some((off) => off.source !== "ADMIN") ||
      (subscription.status === "DISABLED" && subscription.switch_offs.length === 0);
    const canLift = isHeld && permissions.includes("SUBSCRIPTIONS_HOLD_LIFT");
    const canForce = isOffByShop && permissions.includes("SUBSCRIPTIONS_STATUS_MANAGE");
    if (permissions.includes("SUBSCRIPTIONS_HOLD_PLACE")) {
      items.push({ label: t(isHeld ? "subscriptions.actions.changeHold" : "subscriptions.actions.hold"), icon: Pause, onClick: () => setIsHolding(true) });
    }
    if (canLift || canForce) {
      items.push({
        label: t("subscriptions.actions.resume"),
        icon: CirclePlay,
        // the shop's own reasons go only with a confirmation; without the right to force, only the pause is lifted
        onClick: canForce ? () => setIsConfirmingResume(true) : () => void liftPause(),
      });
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

  const resumeConfirm = isConfirmingResume ? (
    <ConfirmDialog
      title={t("subscriptions.actions.resumeConfirmTitle")}
      message={[
        subscription.switch_offs.length === 0
          ? t("subscriptions.actions.resumeConfirm")
          : t(
              subscription.switch_offs.some((off) => off.source === "ADMIN")
                ? "subscriptions.actions.resumeConfirmWithPause"
                : "subscriptions.actions.resumeConfirmReasons",
              { reasons: stopsBesidesPause(subscription) },
            ),
        // the panel turns it on with its expiry still past: expired, or the grace config
        new Date(subscription.expire_at) <= new Date() && t("subscriptions.actions.resumeExpired"),
      ]
        .filter(Boolean)
        .join(" ")}
      confirmLabel={t("subscriptions.actions.resume")}
      cancelLabel={t("common.cancel")}
      onConfirm={() => {
        setIsConfirmingResume(false);
        void run(() => enableSubscription(subscription.id), t("subscriptions.actions.resumed"));
      }}
      onCancel={() => setIsConfirmingResume(false)}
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
        {resumeConfirm}
        {panelSync}
        {hold}
        {isShowingQr && <SubscriptionQrDialog url={subscription.url} onClose={() => setIsShowingQr(false)} />}
      </>
    ),
  };
}
