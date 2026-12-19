import { Pause } from "lucide-react";
import { useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";

import { listEventLog } from "@entities/event-log/api";
import { HOLD_REASONS, holdSubscription, type HoldReason, type SubscriptionListItem } from "@entities/subscriptions/api";
import { usePermissions } from "@entities/user/use-current-user";
import { getErrorMessage } from "@shared/api/http";
import { toast } from "@shared/lib/toast";
import { useAsyncResource } from "@shared/lib/use-async-resource";
import { Button } from "@shared/ui/Button";
import { ChoiceChip } from "@shared/ui/ChoiceChip";
import { GLASS_DIALOG_CARD_CLASS, GLASS_DIALOG_FOOTER_CLASS, GLASS_DIALOG_PAD_CLASS } from "@shared/ui/classes";
import { DateTimePickerField } from "@shared/ui/DateTimePickerField";
import { AnimatedHeight } from "@shared/ui/glass/AnimatedHeight";
import { DialogHeader } from "@shared/ui/glass/DialogHeader";
import { Field } from "@shared/ui/glass/Field";
import { TextArea } from "@shared/ui/glass/Input";
import { Switch } from "@shared/ui/glass/Switch";
import { Modal } from "@shared/ui/Modal";
import { useModalClose } from "@shared/ui/modal-hooks";

const MINUTE_MS = 60_000;
const TORRENT_WINDOW_DAYS = 7;
const COMMENT_MAX_LENGTH = 500;

const PRESET_MINUTES = { m30: 30, h1: 60, h24: 24 * 60, d7: 7 * 24 * 60 } as const;
const PRESET_LABEL_KEYS = {
  m30: "subscriptions.hold.m30",
  h1: "subscriptions.hold.h1",
  h24: "subscriptions.hold.h24",
  d7: "subscriptions.hold.d7",
  forever: "subscriptions.hold.untilLifted",
  custom: "subscriptions.hold.custom",
} as const;
const PRESETS = ["m30", "h1", "h24", "d7", "forever", "custom"] as const;
type Preset = (typeof PRESETS)[number];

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
  const { t } = useTranslation();
  const close = useModalClose();
  const permissions = usePermissions();
  const hold = subscription.switch_offs.find((off) => off.source === "ADMIN");
  const isHeld = hold !== undefined;
  const [preset, setPreset] = useState<Preset>(isHeld ? (hold?.until ? "custom" : "forever") : "h24");
  const [custom, setCustom] = useState(hold?.until ? toLocalInput(hold.until) : "");
  const [reason, setReason] = useState<HoldReason>(hold?.reason ?? "TORRENT");
  const [comment, setComment] = useState(hold?.comment ?? "");
  const [isSilent, setIsSilent] = useState(hold ? !hold.notify_customer : false);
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
        notify_customer: !isSilent,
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
            <div className={GLASS_DIALOG_CARD_CLASS}>
              <Field label={t("subscriptions.hold.until")}>
                <div className="flex flex-wrap gap-2">
                  {PRESETS.map((item) => (
                    <ChoiceChip key={item} active={preset === item} onClick={() => setPreset(item)}>
                      {t(PRESET_LABEL_KEYS[item])}
                    </ChoiceChip>
                  ))}
                </div>
              </Field>
              {preset === "custom" && (
                <DateTimePickerField
                  value={custom}
                  onChange={setCustom}
                  placeholder={t("subscriptions.hold.custom")}
                  variant="well"
                />
              )}
              <Field label={t("subscriptions.hold.reason")} hint={reportCount > 0 ? t("subscriptions.hold.torrents", { count: reportCount }) : undefined}>
                <div className="flex flex-wrap gap-2">
                  {HOLD_REASONS.map((item) => (
                    <ChoiceChip key={item} active={reason === item} onClick={() => setReason(item)}>
                      {t(`subscriptions.hold.reasons.${item}`)}
                    </ChoiceChip>
                  ))}
                </div>
              </Field>
              <Field label={t("subscriptions.hold.comment")}>
                <TextArea
                  rows={3}
                  maxLength={COMMENT_MAX_LENGTH}
                  value={comment}
                  onChange={(event) => setComment(event.target.value)}
                  placeholder={t("subscriptions.hold.commentPlaceholder")}
                />
              </Field>
              <div className="flex items-center justify-between gap-3 text-sm">
                <span>{t("subscriptions.hold.silent")}</span>
                <Switch checked={isSilent} onChange={setIsSilent} />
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
