import type { ParseKeys } from "i18next";
import { ArrowUpRight, CalendarDays, CreditCard, FileText, Hash, Repeat, RotateCcw, SearchCheck, Smartphone, XCircle } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import Markdown from "react-markdown";

import {
  getRecurringConsent,
  runRecurringAction,
  type RecurringAction,
  type RecurringPaymentItem,
} from "@entities/transactions/recurring-api";
import { usePermissions } from "@entities/user/use-current-user";
import { getErrorMessage } from "@shared/api/http";
import { formatDuration } from "@shared/lib/duration";
import { useOpenEntity } from "@shared/lib/entity-dialogs";
import { formatMoney } from "@shared/lib/format";
import { formatDate, formatDateTime } from "@shared/lib/relative-time";
import { toast } from "@shared/lib/toast";
import { useAsyncResource } from "@shared/lib/use-async-resource";
import type { BadgeTone } from "@shared/ui/Badge";
import { Button } from "@shared/ui/Button";
import { ConfirmDialog } from "@shared/ui/ConfirmDialog";
import { DialogCard } from "@shared/ui/glass/DialogCard";
import { DialogHeader } from "@shared/ui/glass/DialogHeader";
import { IconCircle } from "@shared/ui/glass/IconCircle";
import { InfoRow } from "@shared/ui/InfoRow";
import { KpiTile } from "@shared/ui/KpiTile";
import { Modal } from "@shared/ui/Modal";
import { Tag } from "@shared/ui/Tag";
import { GLASS_DIALOG_BODY_CLASS, GLASS_DIALOG_CARD_CLASS } from "@shared/ui/classes";

import { RECURRING_STATE_ICON, RECURRING_STATE_TONE } from "./state-tone";

// the hint plate in the state's tone
const HINT_TONE_CLASS: Record<BadgeTone, string> = {
  success: "border-success/20 bg-success/[0.06]",
  warning: "border-warning/20 bg-warning/[0.06]",
  error: "border-error/20 bg-error/[0.06]",
  neutral: "border-tint/[0.08] bg-tint/[0.03]",
  accent: "border-primary/20 bg-primary/[0.06]",
  violet: "border-violet-400/20 bg-violet-400/[0.06]",
};

export function RecurringPaymentDialog({
  item,
  onClose,
  onChanged,
}: {
  item: RecurringPaymentItem;
  onClose: () => void;
  onChanged: () => void;
}) {
  return (
    <Modal onClose={onClose} size="lg" scrollable>
      <RecurringPaymentContent item={item} onChanged={onChanged} onClose={onClose} />
    </Modal>
  );
}

function RecurringPaymentContent({
  item,
  onChanged,
  onClose,
}: {
  item: RecurringPaymentItem;
  onChanged: () => void;
  onClose: () => void;
}) {
  const { t, i18n } = useTranslation();
  const permissions = usePermissions();
  const { openOrder, openSubscription } = useOpenEntity();
  const [running, setRunning] = useState<RecurringAction | null>(null);
  const [isConfirmingClose, setIsConfirmingClose] = useState(false);
  const canViewConsent = permissions.includes("TRANSACTIONS_RECURRING_CONSENT_VIEW");
  const [consentState] = useAsyncResource((signal) =>
    canViewConsent ? getRecurringConsent(item.subscription_id, signal) : Promise.resolve(null),
  );
  const consent = consentState.kind === "ready" ? consentState.data : null;
  const none = t("common.none");
  const copyDate = (value: string | null) => (value ? formatDateTime(value, i18n.language) : undefined);
  const date = (value: string | null) => copyDate(value) ?? none;
  const savedCard = item.has_saved_method ? t("common.yes") : t("common.no");
  const consentChannel = consent ? t(`transactions.channel.${consent.channel}`) : "";
  const expired = new Date(item.expire_at).getTime() < Date.now();
  const reason = item.last_error;
  // only the reasons an admin can act on have a hint
  const hintKey = `transactions.recurring.hints.${reason}`;
  const hint = reason && i18n.exists(hintKey) ? t(hintKey as ParseKeys) : "";
  const tone = RECURRING_STATE_TONE[item.state];

  const run = async (action: RecurringAction) => {
    setRunning(action);
    try {
      await runRecurringAction(item.subscription_id, action, item.pending_transaction_id);
      toast.success(t("transactions.recurring.actions.done"));
      onChanged();
      onClose();
    } catch (error) {
      toast.error(getErrorMessage(error, t("common.errors.generic")));
    } finally {
      setRunning(null);
    }
  };

  const canCheck = item.can_check && permissions.includes("TRANSACTIONS_RECURRING_CHECK");
  const canClose = item.can_close && permissions.includes("TRANSACTIONS_RECURRING_CLOSE");
  const canRetry = item.can_retry && permissions.includes("TRANSACTIONS_RECURRING_RETRY");
  const canOpenOrder = item.pending_transaction_id !== null && permissions.includes("TRANSACTIONS_DETAIL_VIEW");

  return (
    <>
      <DialogHeader
        icon={Repeat}
        title={t("transactions.recurring.dialog.title", { id: item.subscription_id })}
        subtitle={`${item.user_name ?? none} · ${item.plan_name}`}
      />

      <div className={GLASS_DIALOG_BODY_CLASS}>
        <div className="flex flex-col gap-3">
          <div className="grid grid-cols-2 gap-3">
            <KpiTile
              glass
              label={t("transactions.recurring.limit")}
              value={item.amount_limit && item.currency ? formatMoney(item.amount_limit, item.currency, i18n.language, true) : none}
              hint={item.duration_days ? formatDuration(item.duration_days, t) : undefined}
            />
            <KpiTile
              glass
              label={t("transactions.recurring.dialog.expiry")}
              value={formatDate(item.expire_at, i18n.language)}
              hint={expired ? t("transactions.recurring.dialog.expired") : undefined}
            />
          </div>

          <div className={GLASS_DIALOG_CARD_CLASS}>
            <div className="flex items-center gap-3">
              <IconCircle tone={tone} icon={RECURRING_STATE_ICON[item.state]} />
              <div className="flex min-w-0 flex-col">
                <span className="text-base font-semibold text-foreground">
                  {t(`transactions.recurring.states.${item.state}`)}
                </span>
                {reason && (
                  <span className="text-sm text-muted-foreground">
                    {t(`transactions.recurring.reasons.${reason}` as ParseKeys, { defaultValue: reason })}
                  </span>
                )}
              </div>
            </div>
            {item.first_failure_at && (
              <div className="flex flex-wrap gap-2">
                <Tag>
                  {t("transactions.recurring.dialog.firstFailureAt", {
                    date: formatDateTime(item.first_failure_at, i18n.language),
                  })}
                </Tag>
                {item.retry_count > 0 && (
                  <Tag>{t("transactions.recurring.dialog.retries", { count: item.retry_count })}</Tag>
                )}
              </div>
            )}
            {hint && (
              <p className={`rounded-xl border px-3 py-2.5 text-sm leading-relaxed text-foreground/80 ${HINT_TONE_CLASS[tone]}`}>
                {hint}
              </p>
            )}
            {(canCheck || canClose || canRetry) && (
              <div className="flex flex-wrap gap-2">
                {canClose && (
                  <Button variant="glassDanger" onClick={() => setIsConfirmingClose(true)} isLoading={running === "close"}>
                    <XCircle className="size-4" />
                    {t("transactions.recurring.actions.close")}
                  </Button>
                )}
                <span className="flex-1" />
                {canCheck && (
                  <Button variant="glass" onClick={() => void run("check")} isLoading={running === "check"}>
                    <SearchCheck className="size-4" />
                    {t("transactions.recurring.actions.check")}
                  </Button>
                )}
                {canRetry && (
                  <Button variant="glassAccent" onClick={() => void run("retry")} isLoading={running === "retry"}>
                    <RotateCcw className="size-4" />
                    {t("transactions.recurring.actions.retry")}
                  </Button>
                )}
              </div>
            )}
          </div>

          <DialogCard title={t("transactions.recurring.dialog.sections.payment")} icon={CreditCard}>
            <InfoRow
              icon={Hash}
              label={t("transactions.recurring.dialog.order")}
              copyValue={item.pending_transaction_id !== null ? String(item.pending_transaction_id) : undefined}
              mono
            >
              {item.pending_transaction_id !== null ? `#${item.pending_transaction_id}` : none}
            </InfoRow>
            <InfoRow icon={Hash} label={t("transactions.recurring.dialog.providerId")} copyValue={item.external_payment_id ?? undefined} mono>
              {item.external_payment_id ?? none}
            </InfoRow>
            <InfoRow icon={CalendarDays} label={t("transactions.recurring.dialog.submitted")} copyValue={copyDate(item.submitted_at)} mono>
              {date(item.submitted_at)}
            </InfoRow>
            <InfoRow icon={CalendarDays} label={t("transactions.recurring.dialog.nextAttempt")} copyValue={copyDate(item.next_attempt_at)} mono>
              {date(item.next_attempt_at)}
            </InfoRow>
            <InfoRow icon={CreditCard} label={t("transactions.recurring.dialog.savedCard")} copyValue={savedCard}>
              {savedCard}
            </InfoRow>
          </DialogCard>

          {consent && (
            <DialogCard title={t("transactions.recurring.dialog.sections.consent")} icon={FileText}>
              <InfoRow icon={CalendarDays} label={t("transactions.recurring.dialog.acceptedAt")} copyValue={copyDate(consent.accepted_at)} mono>
                {formatDateTime(consent.accepted_at, i18n.language)}
              </InfoRow>
              <InfoRow icon={Smartphone} label={t("transactions.details.channel")} copyValue={consentChannel}>
                {consentChannel}
              </InfoRow>
              {consent.revoked_at && (
                <InfoRow icon={XCircle} label={t("transactions.recurring.dialog.revokedAt")} copyValue={copyDate(consent.revoked_at)} mono>
                  {formatDateTime(consent.revoked_at, i18n.language)}
                </InfoRow>
              )}
            </DialogCard>
          )}
          {consent && (
            <DialogCard title={t("transactions.recurring.dialog.termsText")} icon={FileText} collapsible>
              <div className="px-2 py-1.5 text-sm leading-relaxed text-foreground/80 [&_h1]:mb-2 [&_h1]:font-semibold [&_h1]:text-foreground [&_h2]:mb-2 [&_h2]:mt-4 [&_h2]:font-semibold [&_h2]:text-foreground [&_li]:ml-5 [&_li]:list-disc [&_p]:mb-3 [&_ul]:mb-3">
                <Markdown skipHtml>{consent.terms.text}</Markdown>
              </div>
            </DialogCard>
          )}
        </div>
      </div>

      <div className="grid shrink-0 auto-cols-fr grid-flow-col gap-2 border-t border-tint/[0.08] p-4">
        <Button variant="glass" onClick={() => openSubscription(item.subscription_id)}>
          <Repeat className="size-3.5" />
          <span className="truncate">{t("transactions.recurring.dialog.openSubscription")}</span>
          <ArrowUpRight className="size-3.5" />
        </Button>
        {canOpenOrder && (
          <Button variant="glass" onClick={() => openOrder(item.pending_transaction_id!)}>
            <Hash className="size-3.5" />
            <span className="truncate">{t("transactions.recurring.dialog.openOrder")}</span>
            <ArrowUpRight className="size-3.5" />
          </Button>
        )}
      </div>

      {isConfirmingClose && (
        <ConfirmDialog
          title={t("transactions.recurring.actions.closeTitle")}
          message={t("transactions.recurring.actions.closeMessage")}
          confirmLabel={t("transactions.recurring.actions.close")}
          cancelLabel={t("common.cancel")}
          danger
          onCancel={() => setIsConfirmingClose(false)}
          onConfirm={() => {
            setIsConfirmingClose(false);
            void run("close");
          }}
        />
      )}
    </>
  );
}
