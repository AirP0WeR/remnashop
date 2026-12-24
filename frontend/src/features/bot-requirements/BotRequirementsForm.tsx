import { Ban, ClipboardCheck, Gift, Megaphone, ShieldCheck } from "lucide-react";
import { useEffect, useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";

import { getBotRequirements, updateBotRequirements, type CaptchaMode } from "@entities/settings/api";
import { usePermissions } from "@entities/user/use-current-user";
import { getErrorMessage } from "@shared/api/http";
import { toast } from "@shared/lib/toast";
import { useAsyncResource } from "@shared/lib/use-async-resource";
import { ErrorState } from "@shared/ui/glass/EmptyState";
import { Field } from "@shared/ui/glass/Field";
import { Row } from "@shared/ui/glass/Row";
import { Section, SectionRows } from "@shared/ui/glass/Section";
import { Switch } from "@shared/ui/glass/Switch";
import { PillTabs } from "@shared/ui/PillTabs";
import { SaveFooter } from "@shared/ui/SaveFooter";
import { SegmentedPills } from "@shared/ui/SegmentedPills";
import { Spinner } from "@shared/ui/Spinner";

const CAPTCHA_MODES: CaptchaMode[] = ["ALWAYS", "SURGE"];

// one choice over two flags: trial_channel_guard, revoke_trial_on_channel_leave
type TrialOnLeave = "keep" | "pause" | "revoke";

const TRIAL_ON_LEAVE_HINTS = {
  keep: "settings.botRequirements.trialOnLeaveKeepHint",
  pause: "settings.botRequirements.trialOnLeavePauseHint",
  revoke: "settings.botRequirements.trialOnLeaveRevokeHint",
} as const satisfies Record<TrialOnLeave, string>;

function trialOnLeaveOf(guard: boolean, revoke: boolean): TrialOnLeave {
  if (!guard) return "keep";
  return revoke ? "revoke" : "pause";
}

interface BotRequirementsFormProps {
  /** the channel card on this page was saved: whether it now has both the id and the link */
  channelReady: boolean | null;
}

export function BotRequirementsForm({ channelReady }: BotRequirementsFormProps) {
  const { t } = useTranslation();
  const canManage = usePermissions().includes("BOT_REQUIREMENTS_MANAGE");
  const [state, , setData] = useAsyncResource(getBotRequirements);
  const [channelRequired, setChannelRequired] = useState(false);
  const [trialOnLeave, setTrialOnLeave] = useState<TrialOnLeave>("keep");
  const [revokeOnBlock, setRevokeOnBlock] = useState(false);
  const [trialCaptchaEnabled, setTrialCaptchaEnabled] = useState(false);
  const [trialCaptchaMode, setTrialCaptchaMode] = useState<CaptchaMode>("SURGE");
  const [isSubmitting, setIsSubmitting] = useState(false);

  useEffect(() => {
    if (state.kind !== "ready") return;
    setChannelRequired(state.data.channel_required);
    setTrialOnLeave(trialOnLeaveOf(state.data.trial_channel_guard, state.data.revoke_trial_on_channel_leave));
    setRevokeOnBlock(state.data.revoke_trial_on_bot_block);
    setTrialCaptchaEnabled(state.data.trial_captcha_enabled);
    setTrialCaptchaMode(state.data.trial_captcha_mode);
  }, [state]);

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault();
    setIsSubmitting(true);
    try {
      const requirements = await updateBotRequirements({
        channel_required: channelRequired,
        trial_channel_guard: trialOnLeave !== "keep",
        revoke_trial_on_channel_leave: trialOnLeave === "revoke",
        revoke_trial_on_bot_block: revokeOnBlock,
        trial_captcha_enabled: trialCaptchaEnabled,
        trial_captcha_mode: trialCaptchaMode,
      });
      setData(requirements);
      toast.success(t("common.saved"));
    } catch (err) {
      toast.error(getErrorMessage(err, t("common.errors.generic")));
    } finally {
      setIsSubmitting(false);
    }
  };

  const saved = state.kind === "ready" ? state.data : null;
  const hasChannel = channelReady ?? (saved !== null && saved.channel_id !== null && saved.channel_url !== null);
  const dirty =
    saved !== null &&
    (channelRequired !== saved.channel_required ||
      trialOnLeave !== trialOnLeaveOf(saved.trial_channel_guard, saved.revoke_trial_on_channel_leave) ||
      revokeOnBlock !== saved.revoke_trial_on_bot_block ||
      trialCaptchaEnabled !== saved.trial_captcha_enabled ||
      trialCaptchaMode !== saved.trial_captcha_mode);

  return (
    <form onSubmit={(event) => void handleSubmit(event)}>
      <Section
        icon={ClipboardCheck}
        title={t("settings.botRequirements.title")}
        description={t("settings.botRequirements.description")}
        footer={
          state.kind === "ready" &&
          canManage && <SaveFooter dirty={dirty} saving={isSubmitting} />
        }
      >
        {state.kind === "loading" && <Spinner size="card" />}
        {state.kind === "error" && <ErrorState text={t("common.loadError")} />}
        {state.kind === "ready" && (
          <fieldset disabled={!canManage} className="contents">
            <SectionRows>
              <Row
                icon={Ban}
                label={t("settings.botRequirements.trialOnBotBlock")}
                description={t("settings.botRequirements.trialOnBotBlockHint")}
              >
                <Switch checked={revokeOnBlock} onChange={setRevokeOnBlock} />
              </Row>
              <Row
                icon={ShieldCheck}
                label={t("settings.botRequirements.trialCaptcha")}
                description={t("settings.botRequirements.trialCaptchaHint")}
                expanded={trialCaptchaEnabled}
                chevron={false}
                panel={
                  <Field label={t("settings.botRequirements.trialCaptchaMode")} hint={t("settings.cabinetAuth.captcha.modeHint")}>
                    <PillTabs
                      items={CAPTCHA_MODES.map((mode) => ({ key: mode, label: t(`settings.cabinetAuth.captcha.modes.${mode}`) }))}
                      activeKey={trialCaptchaMode}
                      onSelect={setTrialCaptchaMode}
                      disabled={!canManage}
                    />
                  </Field>
                }
              >
                <Switch checked={trialCaptchaEnabled} onChange={setTrialCaptchaEnabled} />
              </Row>
            </SectionRows>
            <SectionRows divided>
              <Row
                icon={Megaphone}
                label={t("settings.botRequirements.channelLabel")}
                description={t(hasChannel ? "settings.botRequirements.channelHint" : "settings.botRequirements.channelMissingHint")}
              >
                <Switch
                  checked={channelRequired}
                  onChange={setChannelRequired}
                  disabled={!canManage || (!hasChannel && !channelRequired)}
                />
              </Row>
              <Row
                icon={Gift}
                label={t("settings.botRequirements.trialOnLeave")}
                description={t(TRIAL_ON_LEAVE_HINTS[trialOnLeave])}
              >
                <SegmentedPills
                  value={trialOnLeave}
                  onChange={setTrialOnLeave}
                  options={[
                    { value: "keep", label: t("settings.botRequirements.trialOnLeaveKeep") },
                    { value: "pause", label: t("settings.botRequirements.trialOnLeavePause") },
                    { value: "revoke", label: t("settings.botRequirements.trialOnLeaveRevoke") },
                  ]}
                  disabled={!canManage || !channelRequired}
                />
              </Row>
            </SectionRows>
          </fieldset>
        )}
      </Section>
    </form>
  );
}
