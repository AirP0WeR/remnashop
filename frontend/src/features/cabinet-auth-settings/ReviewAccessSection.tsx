import { RefreshCw, UserCheck } from "lucide-react";
import { useId, useState } from "react";
import { useTranslation } from "react-i18next";

import { getReviewAccess, issueReviewAccess, revokeReviewAccess, updateReviewAccess } from "@entities/settings/api";
import { usePermissions } from "@entities/user/use-current-user";
import { getErrorMessage } from "@shared/api/http";
import { formatDate } from "@shared/lib/relative-time";
import { toast } from "@shared/lib/toast";
import { useAsyncResource } from "@shared/lib/use-async-resource";
import { Button } from "@shared/ui/Button";
import { ConfirmDialog } from "@shared/ui/ConfirmDialog";
import { ErrorState } from "@shared/ui/glass/EmptyState";
import { Field } from "@shared/ui/glass/Field";
import { CopyInput } from "@shared/ui/glass/Input";
import { Section, SectionFields } from "@shared/ui/glass/Section";
import { StatusPill } from "@shared/ui/glass/StatusPill";
import { StatusSwitch } from "@shared/ui/glass/StatusSwitch";
import { Switch } from "@shared/ui/glass/Switch";
import { Spinner } from "@shared/ui/Spinner";

type Confirming = "reissue" | "revoke" | null;

export function ReviewAccessSection() {
  const { t, i18n } = useTranslation();
  const permissions = usePermissions();
  const canIssue = permissions.includes("CABINET_REVIEW_ACCESS_ISSUE");
  const canRevoke = permissions.includes("CABINET_REVIEW_ACCESS_REVOKE");
  const canUpdate = permissions.includes("CABINET_REVIEW_ACCESS_UPDATE");
  const [state, reload, setData] = useAsyncResource(getReviewAccess);
  const [confirming, setConfirming] = useState<Confirming>(null);
  const [isBusy, setIsBusy] = useState(false);
  const id = useId();

  const enabled = state.kind === "ready" && state.data.enabled;

  const issue = async () => {
    setConfirming(null);
    setIsBusy(true);
    try {
      setData(await issueReviewAccess());
      toast.success(t("settings.reviewAccess.issued"));
    } catch (err) {
      toast.error(getErrorMessage(err, t("common.errors.generic")));
    } finally {
      setIsBusy(false);
    }
  };

  const setRecurringConsent = async (value: boolean) => {
    setIsBusy(true);
    try {
      setData(await updateReviewAccess({ recurring_consent: value }));
      toast.success(t("common.saved"));
    } catch (err) {
      toast.error(getErrorMessage(err, t("common.errors.generic")));
    } finally {
      setIsBusy(false);
    }
  };

  const revoke = async () => {
    setConfirming(null);
    setIsBusy(true);
    try {
      await revokeReviewAccess();
      reload();
      toast.success(t("settings.reviewAccess.revoked"));
    } catch (err) {
      toast.error(getErrorMessage(err, t("common.errors.generic")));
    } finally {
      setIsBusy(false);
    }
  };

  return (
    <Section
      icon={UserCheck}
      title={t("settings.reviewAccess.title")}
      description={t("settings.reviewAccess.description")}
      asideFullOnPhone
      aside={
        state.kind === "ready" && (
          <>
            {enabled && canIssue && (
              <Button variant="glass" icon={RefreshCw} disabled={isBusy} onClick={() => setConfirming("reissue")}>
                {t("settings.reviewAccess.reissue")}
              </Button>
            )}
            <StatusSwitch
              fillOnPhone
              checked={enabled}
              saved={enabled}
              label={t(enabled ? "settings.reviewAccess.status.enabled" : "settings.reviewAccess.status.disabled")}
              disabled={isBusy || !(enabled ? canRevoke : canIssue)}
              onChange={(on) => (on ? void issue() : setConfirming("revoke"))}
            />
          </>
        )
      }
    >
      {state.kind === "loading" && <Spinner size="card" />}
      {state.kind === "error" && <ErrorState text={t("common.loadError")} />}
      {state.kind === "ready" && (
        <SectionFields>
          {state.data.url ? (
            <Field label={t("settings.reviewAccess.link")} htmlFor={`${id}-url`}>
              <CopyInput id={`${id}-url`} value={state.data.url} disabled={!enabled} />
            </Field>
          ) : (
            <StatusPill tone="warning">{t("settings.reviewAccess.noCabinetUrl")}</StatusPill>
          )}
          <Field label={t("settings.reviewAccess.login")} htmlFor={`${id}-login`}>
            <CopyInput
              id={`${id}-login`}
              value={enabled ? (state.data.login ?? "") : ""}
              placeholder={t("common.none")}
              disabled={!enabled}
            />
          </Field>
          <Field
            label={t("settings.reviewAccess.password")}
            htmlFor={`${id}-password`}
            info={
              enabled && state.data.expires_at
                ? t("settings.reviewAccess.expires", { date: formatDate(state.data.expires_at, i18n.language) })
                : undefined
            }
          >
            <CopyInput
              id={`${id}-password`}
              value={enabled ? (state.data.password ?? "") : ""}
              placeholder={t("common.none")}
              disabled={!enabled}
            />
          </Field>
          <div className="flex items-center gap-3 pr-0.5">
            <span className="flex min-w-0 flex-1 flex-col">
              <span className="text-sm font-medium text-foreground">{t("settings.reviewAccess.recurringConsent")}</span>
              <span className="text-xs text-muted-foreground">{t("settings.reviewAccess.recurringConsentHint")}</span>
            </span>
            <Switch
              checked={enabled && state.data.recurring_consent}
              onChange={(value) => void setRecurringConsent(value)}
              disabled={isBusy || !enabled || !canUpdate}
            />
          </div>
        </SectionFields>
      )}

      {confirming === "reissue" && (
        <ConfirmDialog
          title={t("settings.reviewAccess.reissueTitle")}
          message={t("settings.reviewAccess.reissueMessage")}
          confirmLabel={t("settings.reviewAccess.reissue")}
          cancelLabel={t("common.cancel")}
          danger
          onConfirm={() => void issue()}
          onCancel={() => setConfirming(null)}
        />
      )}
      {confirming === "revoke" && (
        <ConfirmDialog
          title={t("settings.reviewAccess.revokeTitle")}
          message={t("settings.reviewAccess.revokeMessage")}
          confirmLabel={t("settings.reviewAccess.revokeAction")}
          cancelLabel={t("common.cancel")}
          danger
          onConfirm={() => void revoke()}
          onCancel={() => setConfirming(null)}
        />
      )}
    </Section>
  );
}
