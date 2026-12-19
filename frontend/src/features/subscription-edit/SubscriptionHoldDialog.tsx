import { Ban, CreditCard, Ellipsis, Magnet, Pause, Users } from "lucide-react";
import type { LucideIcon } from "lucide-react";
import { useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";

import { listEventLog } from "@entities/event-log/api";
import { HOLD_REASONS, holdSubscription, type HoldReason, type SubscriptionListItem } from "@entities/subscriptions/api";
import { usePermissions } from "@entities/user/use-current-user";
import { getErrorMessage } from "@shared/api/http";
import { formatDateTime } from "@shared/lib/relative-time";
import { toast } from "@shared/lib/toast";
import { useAsyncResource } from "@shared/lib/use-async-resource";
import { Button } from "@shared/ui/Button";
import { GLASS_DIALOG_CARD_CLASS, GLASS_DIALOG_FOOTER_CLASS, GLASS_DIALOG_PAD_CLASS } from "@shared/ui/classes";
import { DateTimePickerField } from "@shared/ui/DateTimePickerField";
import { AnimatedHeight } from "@shared/ui/glass/AnimatedHeight";
import { DialogHeader } from "@shared/ui/glass/DialogHeader";
import { TextArea } from "@shared/ui/glass/Input";
import { Switch } from "@shared/ui/glass/Switch";
import { Modal } from "@shared/ui/Modal";
import { useModalClose } from "@shared/ui/modal-hooks";
import { Pressable } from "@shared/ui/Pressable";
import { SegmentedPills } from "@shared/ui/SegmentedPills";

const MINUTE_MS = 60_000;
const TORRENT_WINDOW_DAYS = 7;
const COMMENT_MAX_LENGTH = 500;

const PRESET_MINUTES = { m30: 30, h1: 60, h24: 24 * 60, d7: 7 * 24 * 60 } as const;
const PRESETS = ["m30", "h1", "h24", "d7", "forever", "custom"] as const;
type Preset = (typeof PRESETS)[number];
const REASON_ICONS: Record<HoldReason, LucideIcon> = {
  TORRENT: Magnet,
  SHARING: Users,
  ABUSE: Ban,
  PAYMENT_REVIEW: CreditCard,
  OTHER: Ellipsis,
};

// "2026-10-08T18:30" in local time, as DateTimePickerField holds it
function toLocalInput(iso: string): string {
  const date = new Date(iso);
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

interface SubscriptionHoldDialogProps {
  subscription: SubscriptionListItem;
  onChanged: (updated: SubscriptionListItem) => void;
  onClose: () => void;
}

export function SubscriptionHoldDialog({ onClose, ...props }: SubscriptionHoldDialogProps) {
  return (
    <Modal onClose={onClose} size="md">
      <SubscriptionHoldBody {...props} />
    </Modal>
  );
}

function SubscriptionHoldBody({ subscription, onChanged }: Omit<SubscriptionHoldDialogProps, "onClose">) {
  const { t, i18n } = useTranslation();
  const close = useModalClose();
  const permissions = usePermissions();
  const hold = subscription.switch_offs.find((off) => off.source === "ADMIN");
  const isHeld = hold !== undefined;
  const [preset, setPreset] = useState<Preset>(isHeld ? (hold?.until ? "custom" : "forever") : "h24");
  const [custom, setCustom] = useState(hold?.until ? toLocalInput(hold.until) : "");
  const [reason, setReason] = useState<HoldReason>(hold?.reason ?? "TORRENT");
  const [comment, setComment] = useState(hold?.comment ?? "");
  const [notify, setNotify] = useState(hold?.notify_customer ?? true);
  const [isSubmitting, setIsSubmitting] = useState(false);

  const canSeeReports = permissions.includes("EVENT_LOG_VIEW");
  const [reports] = useAsyncResource(async (signal) => {
    if (!canSeeReports) return 0;
    const since = new Date(Date.now() - TORRENT_WINDOW_DAYS * 24 * 60 * MINUTE_MS).toISOString();
    const page = await listEventLog(
      { eventType: "TorrentBlockerReportEvent", targetId: subscription.user_id, occurredFrom: since, pageSize: 1 },
      signal,
    );
    return page.total;
  });
  const reportCount = reports.kind === "ready" ? reports.data : 0;

  const until = (): string | null | undefined => {
    if (preset === "forever") return null;
    if (preset === "custom") return custom ? new Date(custom).toISOString() : undefined;
    return new Date(Date.now() + PRESET_MINUTES[preset] * MINUTE_MS).toISOString();
  };

  const untilPreview = until();
  const reasonLabel = t(`subscriptions.hold.reasons.${reason}`);
  const summaryTitle =
    preset === "custom"
      ? untilPreview
        ? t("subscriptions.hold.for.custom", { date: formatDateTime(untilPreview, i18n.language) })
        : t("subscriptions.hold.pickDate")
      : t(`subscriptions.hold.for.${preset}`);
  const summaryLine =
    preset === "custom" || !untilPreview
      ? reasonLabel
      : `${t("subscriptions.hold.endsAt", { date: formatDateTime(untilPreview, i18n.language) })} · ${reasonLabel}`;

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault();
    const untilValue = until();
    if (untilValue === undefined) return;
    setIsSubmitting(true);
    try {
      const updated = await holdSubscription(subscription.id, {
        until: untilValue,
        reason,
        comment: comment.trim() || null,
        notify_customer: notify,
      });
      toast.success(t(isHeld ? "subscriptions.actions.holdChanged" : "subscriptions.actions.held"));
      onChanged(updated);
      close();
    } catch (err) {
      toast.error(getErrorMessage(err, t("subscriptions.hold.error")));
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <>
      <DialogHeader icon={Pause} title={t(isHeld ? "subscriptions.actions.changeHold" : "subscriptions.hold.title")} subtitle={`#${subscription.id}`} />
      <form onSubmit={(event) => void handleSubmit(event)} className="flex min-h-0 flex-1 flex-col">
        <div className={GLASS_DIALOG_PAD_CLASS}>
          <AnimatedHeight>
            <div className="flex flex-col gap-2">
              <div className="flex flex-col gap-0.5 rounded-xl border border-violet-400/20 bg-violet-400/[0.06] p-3.5">
                <span className="flex items-center gap-2 text-xl font-semibold">
                  <Pause className="size-4 shrink-0 text-violet-300" />
                  {summaryTitle}
                </span>
                <span className="text-sm text-muted-foreground">{summaryLine}</span>
              </div>
              <div className={GLASS_DIALOG_CARD_CLASS}>
                <SegmentedPills
                  stretch
                  value={preset}
                  onChange={setPreset}
                  options={PRESETS.map((item) => ({ value: item, label: t(`subscriptions.hold.short.${item}`) }))}
                />
                {preset === "custom" && (
                  <DateTimePickerField
                    value={custom}
                    onChange={setCustom}
                    placeholder={t("subscriptions.hold.pickDate")}
                    variant="well"
                  />
                )}
                <div className="grid grid-cols-5 gap-1.5">
                  {HOLD_REASONS.map((item) => (
                    <ReasonTile
                      key={item}
                      reason={item}
                      active={reason === item}
                      count={item === "TORRENT" ? reportCount : 0}
                      onSelect={() => setReason(item)}
                    />
                  ))}
                </div>
                {reportCount > 0 && (
                  <span className="text-xs text-muted-foreground">
                    {t("subscriptions.hold.torrents", { count: reportCount })}
                  </span>
                )}
              </div>
              <div className={GLASS_DIALOG_CARD_CLASS}>
                <TextArea
                  rows={3}
                  maxLength={COMMENT_MAX_LENGTH}
                  value={comment}
                  onChange={(event) => setComment(event.target.value)}
                  placeholder={t("subscriptions.hold.comment")}
                />
                <div className="flex items-center justify-between gap-3 text-sm">
                  <span className="flex flex-col">
                    {t("subscriptions.hold.notify")}
                    {notify && (
                      <span className="text-xs text-muted-foreground">{t("subscriptions.hold.commentInNotice")}</span>
                    )}
                  </span>
                  <Switch checked={notify} onChange={setNotify} />
                </div>
              </div>
            </div>
          </AnimatedHeight>
        </div>
        <div className={`${GLASS_DIALOG_FOOTER_CLASS} shrink-0 items-center justify-end`}>
          <Button variant="glass" type="button" onClick={close}>
            {t("common.cancel")}
          </Button>
          <Button variant="glassAccent" type="submit" disabled={preset === "custom" && !custom} isLoading={isSubmitting}>
            {t(isHeld ? "common.save" : "subscriptions.hold.submit")}
          </Button>
        </div>
      </form>
    </>
  );
}

function ReasonTile({
  reason,
  active,
  count,
  onSelect,
}: {
  reason: HoldReason;
  active: boolean;
  count: number;
  onSelect: () => void;
}) {
  const { t } = useTranslation();
  const Icon = REASON_ICONS[reason];
  return (
    <Pressable
      type="button"
      onClick={onSelect}
      className={`relative flex flex-col items-center gap-1.5 rounded-xl border px-1 py-2.5 text-center text-xs font-medium leading-tight transition-colors ${
        active ? "border-primary/35 bg-primary/15 text-primary" : "border-glass-border bg-white/[0.03] hover:bg-white/[0.06]"
      }`}
    >
      <Icon className="size-4" />
      {t(`subscriptions.hold.reasons.${reason}`)}
      {count > 0 && (
        <span className="absolute -top-1.5 -right-1 min-w-4 rounded-full bg-error px-1 text-[11px] font-semibold leading-4 text-white">
          {count}
        </span>
      )}
    </Pressable>
  );
}
