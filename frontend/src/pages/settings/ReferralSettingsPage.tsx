import {
  CalendarDays,
  Coins,
  CreditCard,
  Flag,
  Gift,
  Hash,
  Info,
  Link2,
  Percent,
  Repeat,
  Share2,
  ShoppingBag,
  Ticket,
  UserPlus,
} from "lucide-react";
import { useState, type ComponentType, type FormEvent } from "react";
import { useTranslation } from "react-i18next";

import {
  getReferralSettings,
  resetReferralSettings,
  type ReferralAccrualStrategy,
  type ReferralLevel,
  type InviteeRewardTrigger,
  type ReferralLinkMode,
  type ReferralRewardAmounts,
  type ReferralRewardStrategy,
  type ReferralRewardType,
  type ReferralSettings,
  updateReferralSettings,
} from "@entities/referrals/api";
import { usePermissions } from "@entities/user/use-current-user";
import { getErrorMessage } from "@shared/api/http";
import { currencySymbol } from "@shared/lib/format";
import { toast } from "@shared/lib/toast";
import { useAsyncResource } from "@shared/lib/use-async-resource";
import { blockNonIntegerKeys } from "@shared/lib/number-input";
import { Button } from "@shared/ui/Button";
import { GLASS_INNER_CARD_CLASS } from "@shared/ui/classes";
import { ConfirmDialog } from "@shared/ui/ConfirmDialog";
import { FieldHint } from "@shared/ui/FieldHint";
import { ErrorState } from "@shared/ui/glass/EmptyState";
import { Field } from "@shared/ui/glass/Field";
import { IconCircle } from "@shared/ui/glass/IconCircle";
import { Input } from "@shared/ui/glass/Input";
import { Section } from "@shared/ui/glass/Section";
import { StatusSwitch } from "@shared/ui/glass/StatusSwitch";
import { Switch } from "@shared/ui/glass/Switch";
import { PillTabs } from "@shared/ui/PillTabs";
import { Pressable } from "@shared/ui/Pressable";
import { SaveFooter } from "@shared/ui/SaveFooter";
import { Spinner } from "@shared/ui/Spinner";

const INNER_CARD_CLASS = `flex flex-col gap-3 p-3.5 ${GLASS_INNER_CARD_CLASS}`;
const SWITCH_LABEL_CLASS = "flex items-center gap-1.5 text-sm font-medium text-foreground";

type IconType = ComponentType<{ className?: string }>;

const LEVELS: ReferralLevel[] = [1, 2, 3];
const MAX_PERCENT = 100;
const MAX_INVITEE_REWARD = 3650;
// mirror the backend's limits on one-time links
const MAX_INVITE_TTL_HOURS = 720;
const MAX_INVITE_MAX_ACTIVE = 20;
// the worked example under PERCENT starts from: a payment in the base currency, a term in days
const DEFAULT_EXAMPLE_BASE: Record<ReferralRewardType, string> = { POINTS: "100", EXTRA_DAYS: "30" };

const ACCRUAL_OPTIONS: { value: ReferralAccrualStrategy; icon: IconType }[] = [
  { value: "FIRST_PAYMENT", icon: Flag },
  { value: "EVERY_PAYMENT", icon: Repeat },
];
const REWARD_TYPE_OPTIONS: { value: ReferralRewardType; icon: IconType }[] = [
  { value: "EXTRA_DAYS", icon: CalendarDays },
  { value: "POINTS", icon: Coins },
];
const INVITEE_TRIGGER_OPTIONS: { value: InviteeRewardTrigger; icon: IconType }[] = [
  { value: "REGISTRATION", icon: UserPlus },
  { value: "FIRST_PURCHASE", icon: ShoppingBag },
];
const LINK_MODE_OPTIONS: { value: ReferralLinkMode; icon: IconType }[] = [
  { value: "PERMANENT", icon: Link2 },
  { value: "ONE_TIME", icon: Ticket },
];
const REWARD_STRATEGY_OPTIONS: { value: ReferralRewardStrategy; icon: IconType }[] = [
  { value: "AMOUNT", icon: Hash },
  { value: "PERCENT", icon: Percent },
];

function OptionGroup<T extends string>({
  label,
  value,
  options,
  onChange,
  disabled,
  describe,
  name,
}: {
  label?: string;
  value: T;
  options: { value: T; icon: IconType }[];
  onChange: (value: T) => void;
  disabled: boolean;
  describe: (value: T) => string;
  name: (value: T) => string;
}) {
  const grid = (
    <div className="grid gap-2 sm:grid-cols-2">
      {options.map(({ value: option, icon }) => {
        const isActive = option === value;
        return (
          <Pressable
            key={option}
            type="button"
            disabled={disabled}
            onClick={() => onChange(option)}
            className={`flex items-start gap-3 rounded-xl border p-3 text-left transition-colors disabled:cursor-not-allowed ${
              isActive ? "border-primary/45 bg-primary/[0.07]" : "border-white/[0.08] bg-white/[0.03] enabled:hover:bg-white/[0.06]"
            }`}
          >
            <IconCircle icon={icon} />
            <div className="flex min-w-0 flex-col gap-0.5">
              <span className="text-sm font-medium text-foreground">{name(option)}</span>
              <span className="text-xs leading-snug text-muted-foreground">{describe(option)}</span>
            </div>
          </Pressable>
        );
      })}
    </div>
  );
  return label ? <Field label={label}>{grid}</Field> : grid;
}

export function ReferralSettingsPage() {
  const { t } = useTranslation();
  const [isSaving, setIsSaving] = useState(false);
  const [isResetConfirmOpen, setIsResetConfirmOpen] = useState(false);
  const [isResetting, setIsResetting] = useState(false);

  const [enabled, setEnabled] = useState(false);
  // the status and the unsaved mark compare with what's stored
  const [saved, setSaved] = useState<ReferralSettings | null>(null);
  const [maxLevel, setMaxLevel] = useState(1);
  const [accrualStrategy, setAccrualStrategy] = useState<ReferralAccrualStrategy>("FIRST_PAYMENT");
  const [rewardType, setRewardType] = useState<ReferralRewardType>("EXTRA_DAYS");
  const [rewardStrategy, setRewardStrategy] = useState<ReferralRewardStrategy>("AMOUNT");
  const [rewardAmounts, setRewardAmounts] = useState<ReferralRewardAmounts>({ 1: "", 2: "", 3: "" });
  const [daysRequirePaid, setDaysRequirePaid] = useState(true);
  const [unlimitedRewardDays, setUnlimitedRewardDays] = useState("365");
  const [inviteeRewardType, setInviteeRewardType] = useState<ReferralRewardType>("EXTRA_DAYS");
  const [inviteeRewardTrigger, setInviteeRewardTrigger] = useState<InviteeRewardTrigger>("REGISTRATION");
  const [inviteeRewardAmount, setInviteeRewardAmount] = useState("0");
  const [inviteeEnabled, setInviteeEnabled] = useState(false);
  const [linkMode, setLinkMode] = useState<ReferralLinkMode>("PERMANENT");
  const [inviteTtlHours, setInviteTtlHours] = useState("24");
  const [inviteMaxActive, setInviteMaxActive] = useState("3");
  const [anchorCurrency, setAnchorCurrency] = useState<string | null>(null);
  const [exampleBase, setExampleBase] = useState(DEFAULT_EXAMPLE_BASE);

  const permissions = usePermissions();
  const canManage = permissions.includes("REFERRALS_SETTINGS_MANAGE");
  const canReset = permissions.includes("REFERRALS_SETTINGS_MANAGE");
  const isLocked = !canManage || isSaving;
  // a disabled program's settings stay as they are until it's switched back on
  const areSettingsLocked = isLocked || !enabled;

  const applySettings = (settings: ReferralSettings) => {
    setEnabled(settings.enabled);
    setSaved(settings);
    setMaxLevel(settings.max_level);
    setAccrualStrategy(settings.accrual_strategy);
    setRewardType(settings.reward_type);
    setRewardStrategy(settings.reward_strategy);
    setRewardAmounts(settings.reward_amounts);
    setDaysRequirePaid(settings.days_require_paid_subscription);
    setUnlimitedRewardDays(String(settings.unlimited_reward_days));
    setInviteeRewardType(settings.invitee_reward_type);
    setInviteeRewardTrigger(settings.invitee_reward_trigger);
    setInviteeRewardAmount(String(settings.invitee_reward_amount));
    setInviteeEnabled(settings.invitee_reward_amount > 0);
    setLinkMode(settings.link_mode);
    setInviteTtlHours(String(settings.invite_ttl_hours));
    setInviteMaxActive(String(settings.invite_max_active));
    setAnchorCurrency(settings.anchor_currency);
  };

  const [state] = useAsyncResource(getReferralSettings, { onSuccess: applySettings });

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault();
    setIsSaving(true);
    try {
      const updated = await updateReferralSettings({
        enabled,
        max_level: maxLevel,
        accrual_strategy: accrualStrategy,
        reward_type: rewardType,
        reward_strategy: rewardStrategy,
        reward_amounts: amountsToSave(),
        days_require_paid_subscription: daysRequirePaid,
        unlimited_reward_days: Number(unlimitedRewardDays),
        invitee_reward_type: inviteeRewardType,
        invitee_reward_trigger: inviteeRewardTrigger,
        invitee_reward_amount: inviteeEnabled ? Number(inviteeRewardAmount) || 0 : 0,
        link_mode: linkMode,
        // a field hidden with the PERMANENT mode can't be fixed, so it stays as stored
        ...(linkMode === "ONE_TIME" && {
          invite_ttl_hours: Number(inviteTtlHours),
          invite_max_active: Number(inviteMaxActive),
        }),
      });
      applySettings(updated);
      toast.success(t("referrals.settings.saved"));
    } catch (err) {
      toast.error(getErrorMessage(err, t("referrals.settings.error")));
    } finally {
      setIsSaving(false);
    }
  };

  const handleReset = async () => {
    setIsResetConfirmOpen(false);
    setIsResetting(true);
    try {
      applySettings(await resetReferralSettings());
      toast.success(t("referrals.settings.resetSuccess"));
    } catch (err) {
      toast.error(getErrorMessage(err, t("referrals.settings.resetError")));
    } finally {
      setIsResetting(false);
    }
  };

  if (state.kind === "loading") return <Spinner size="page" />;
  if (state.kind === "error") {
    return (
      <Section
        icon={Share2}
        title={t("referrals.settings.programTitle")}
        description={t("referrals.settings.programDescription")}
      >
        <ErrorState text={t("common.loadError")} />
      </Section>
    );
  }

  const isPercent = rewardStrategy === "PERCENT";
  const rewardUnit = (amount: number) => t(`referrals.units.${rewardType}`, { count: amount });
  // mirrors the backend: percent of the example base, rounded down, at least 1
  const rewardFor = (level: ReferralLevel): number => {
    const value = Number(rewardAmounts[level]) || 0;
    if (!isPercent || value <= 0) return value;
    return Math.max(1, Math.floor(((Number(exampleBase[rewardType]) || 0) * value) / 100));
  };
  const activeLevels = LEVELS.filter((level) => level <= maxLevel);
  const isAmountInvalid = (level: ReferralLevel) => {
    const value = Number(rewardAmounts[level]);
    return !Number.isInteger(value) || value < 1 || (isPercent && value > MAX_PERCENT);
  };
  const isLevelInvalid = (level: ReferralLevel) => enabled && isAmountInvalid(level);
  const hasInvalidLevel = activeLevels.some(isLevelInvalid);
  // a field locked or hidden by now can't be fixed, so it goes back to what's stored
  const amountsToSave = () => {
    const amounts = { ...rewardAmounts };
    for (const level of LEVELS) {
      if (saved !== null && isAmountInvalid(level)) amounts[level] = saved.reward_amounts[level];
    }
    return amounts;
  };
  // mirrors the backend: a whole number of 1..MAX_INVITEE_REWARD, 0 when switched off
  const isUnlimitedDaysInvalid =
    !/^\d+$/.test(unlimitedRewardDays) || Number(unlimitedRewardDays) < 1 || Number(unlimitedRewardDays) > MAX_INVITEE_REWARD;
  const isInviteeInvalid =
    inviteeEnabled &&
    (!/^\d+$/.test(inviteeRewardAmount) || Number(inviteeRewardAmount) < 1 || Number(inviteeRewardAmount) > MAX_INVITEE_REWARD);
  const isWholeInRange = (value: string, max: number) => /^\d+$/.test(value) && Number(value) >= 1 && Number(value) <= max;
  const isOneTime = linkMode === "ONE_TIME";
  const isTtlInvalid = isOneTime && !isWholeInRange(inviteTtlHours, MAX_INVITE_TTL_HOURS);
  const isMaxActiveInvalid = isOneTime && !isWholeInRange(inviteMaxActive, MAX_INVITE_MAX_ACTIVE);
  const dimmed = enabled ? "" : "opacity-45";
  const savedInviteeAmount = saved?.invitee_reward_amount ?? 0;
  const dirty =
    saved !== null &&
    (enabled !== saved.enabled ||
      maxLevel !== saved.max_level ||
      accrualStrategy !== saved.accrual_strategy ||
      rewardType !== saved.reward_type ||
      rewardStrategy !== saved.reward_strategy ||
      activeLevels.some((level) => rewardAmounts[level] !== saved.reward_amounts[level]) ||
      daysRequirePaid !== saved.days_require_paid_subscription ||
      unlimitedRewardDays !== String(saved.unlimited_reward_days) ||
      linkMode !== saved.link_mode ||
      (isOneTime &&
        (inviteTtlHours !== String(saved.invite_ttl_hours) || inviteMaxActive !== String(saved.invite_max_active))) ||
      inviteeEnabled !== savedInviteeAmount > 0 ||
      (inviteeEnabled &&
        (inviteeRewardType !== saved.invitee_reward_type ||
          inviteeRewardTrigger !== saved.invitee_reward_trigger ||
          inviteeRewardAmount !== String(savedInviteeAmount))));
  const resetButton = canReset && (
    <Button variant="glassDanger" isLoading={isResetting} onClick={() => setIsResetConfirmOpen(true)}>
      {t("common.reset")}
    </Button>
  );

  return (
    <form onSubmit={(event) => void handleSubmit(event)}>
      <Section
        icon={Share2}
        title={
          <>
            {t("referrals.settings.programTitle")}
            <FieldHint text={t("referrals.settings.enabledHint")} />
          </>
        }
        description={t("referrals.settings.programDescription")}
        aside={
          saved !== null && (
            <StatusSwitch
              checked={enabled}
              onChange={setEnabled}
              saved={saved.enabled}
              disabled={isLocked}
              label={saved.enabled ? t("referrals.settings.status.enabled") : t("referrals.settings.status.disabled")}
            />
          )
        }
        footer={
          canManage ? (
            <SaveFooter
              dirty={dirty}
              saving={isSaving}
              disabled={hasInvalidLevel || isInviteeInvalid || isUnlimitedDaysInvalid || isTtlInvalid || isMaxActiveInvalid}
              beside={resetButton}
            />
          ) : (
            resetButton && <div className="mt-4 flex items-center gap-3">{resetButton}</div>
          )
        }
      >
        <div className={`mt-4 grid items-start gap-3 transition-opacity lg:grid-cols-2 ${dimmed}`}>
          <div className="flex min-w-0 flex-col gap-3">
            <div className={INNER_CARD_CLASS}>
              <OptionGroup
                label={t("referrals.settings.accrualLabel")}
                value={accrualStrategy}
                options={ACCRUAL_OPTIONS}
                onChange={setAccrualStrategy}
                disabled={areSettingsLocked}
                name={(value) => t(`referrals.settings.accrual.${value}`)}
                describe={(value) => t(`referrals.settings.accrualDescription.${value}`)}
              />
            </div>
            <div className={INNER_CARD_CLASS}>
              <OptionGroup
                label={t("referrals.settings.rewardTypeLabel")}
                value={rewardType}
                options={REWARD_TYPE_OPTIONS}
                onChange={setRewardType}
                disabled={areSettingsLocked}
                name={(value) => t(`referrals.settings.rewardType.${value}`)}
                describe={(value) => t(`referrals.settings.rewardTypeDescription.${value}`)}
              />
              {rewardType === "EXTRA_DAYS" && (
                <div className="flex items-center justify-between gap-3">
                  <span className={SWITCH_LABEL_CLASS}>
                    {t("referrals.settings.daysRequirePaidLabel")}
                    <FieldHint text={t("referrals.settings.daysRequirePaidHint")} />
                  </span>
                  <Switch checked={daysRequirePaid} onChange={setDaysRequirePaid} disabled={areSettingsLocked} />
                </div>
              )}
            </div>
            <div className={INNER_CARD_CLASS}>
              <OptionGroup
                label={t("referrals.settings.rewardStrategyLabel")}
                value={rewardStrategy}
                options={REWARD_STRATEGY_OPTIONS}
                onChange={setRewardStrategy}
                disabled={areSettingsLocked}
                name={(value) => t(`referrals.settings.rewardStrategy.${value}`)}
                describe={(value) =>
                  value === "PERCENT"
                    ? t(`referrals.settings.rewardStrategyDescription.PERCENT.${rewardType}`)
                    : t("referrals.settings.rewardStrategyDescription.AMOUNT")
                }
              />
              {rewardType === "EXTRA_DAYS" && rewardStrategy === "PERCENT" && (
                <div className="flex items-center justify-between gap-3">
                  <label htmlFor="referrals-unlimited-days" className={SWITCH_LABEL_CLASS}>
                    {t("referrals.settings.unlimitedRewardDaysLabel")}
                    <FieldHint text={t("referrals.settings.unlimitedRewardDaysHint")} />
                  </label>
                  <Input
                    className="w-28 shrink-0"
                    id="referrals-unlimited-days"
                    type="number"
                    onKeyDown={blockNonIntegerKeys}
                    min={1}
                    max={MAX_INVITEE_REWARD}
                    step="1"
                    value={unlimitedRewardDays}
                    disabled={areSettingsLocked}
                    onChange={(event) => setUnlimitedRewardDays(event.target.value)}
                    aria-invalid={isUnlimitedDaysInvalid}
                    suffix={t("referrals.units.EXTRA_DAYS", { count: Number(unlimitedRewardDays) || 0 })}
                  />
                </div>
              )}
            </div>
            <div className={INNER_CARD_CLASS}>
              <OptionGroup
                label={t("referrals.settings.links.label")}
                value={linkMode}
                options={LINK_MODE_OPTIONS}
                onChange={setLinkMode}
                disabled={areSettingsLocked}
                name={(value) => t(`referrals.settings.links.mode.${value}`)}
                describe={(value) => t(`referrals.settings.links.modeDescription.${value}`)}
              />
              {isOneTime && (
                <>
                  <div className="flex items-center justify-between gap-3">
                    <label htmlFor="referrals-invite-ttl" className={SWITCH_LABEL_CLASS}>
                      {t("referrals.settings.links.ttlLabel")}
                      <FieldHint text={t("referrals.settings.links.ttlHint")} />
                    </label>
                    <Input
                      className="w-28 shrink-0"
                      id="referrals-invite-ttl"
                      type="number"
                      onKeyDown={blockNonIntegerKeys}
                      min={1}
                      max={MAX_INVITE_TTL_HOURS}
                      step="1"
                      value={inviteTtlHours}
                      disabled={areSettingsLocked}
                      onChange={(event) => setInviteTtlHours(event.target.value)}
                      aria-invalid={isTtlInvalid}
                      suffix={t("referrals.settings.links.hoursUnit")}
                    />
                  </div>
                  <div className="flex items-center justify-between gap-3">
                    <label htmlFor="referrals-invite-max" className={SWITCH_LABEL_CLASS}>
                      {t("referrals.settings.links.maxActiveLabel")}
                      <FieldHint text={t("referrals.settings.links.maxActiveHint")} />
                    </label>
                    <Input
                      className="w-28 shrink-0"
                      id="referrals-invite-max"
                      type="number"
                      onKeyDown={blockNonIntegerKeys}
                      min={1}
                      max={MAX_INVITE_MAX_ACTIVE}
                      step="1"
                      value={inviteMaxActive}
                      disabled={areSettingsLocked}
                      onChange={(event) => setInviteMaxActive(event.target.value)}
                      aria-invalid={isMaxActiveInvalid}
                    />
                  </div>
                </>
              )}
              {saved !== null && linkMode !== saved.link_mode && (
                <p className="text-xs text-warning">{t(`referrals.settings.links.switchWarning.${linkMode}`)}</p>
              )}
            </div>
          </div>
          <div className="flex min-w-0 flex-col gap-3">
            <div className={INNER_CARD_CLASS}>
              <div className="flex items-center justify-between gap-3">
                <span className={SWITCH_LABEL_CLASS}>{t("referrals.settings.maxLevelLabel")}</span>
                <div className="w-32 shrink-0">
                  <PillTabs
                    items={LEVELS.map((level) => ({ key: String(level), label: String(level) }))}
                    activeKey={String(maxLevel)}
                    onSelect={(key) => setMaxLevel(Number(key))}
                    disabled={areSettingsLocked}
                  />
                </div>
              </div>
            </div>

            <div className="flex flex-col">
              <div className="flex items-center gap-3 rounded-2xl border border-primary/20 bg-primary/[0.07] p-3.5">
                <div className="flex size-8 shrink-0 items-center justify-center rounded-full bg-primary/15 text-primary">
                  <CreditCard className="size-4" />
                </div>
                <div className="min-w-0 flex-1">
                  <p className="text-sm font-medium text-foreground">{t("referrals.settings.preview.trigger")}</p>
                  <p className="text-xs text-accent-foreground">
                    {t(
                      `referrals.settings.preview.triggerText.${accrualStrategy}.${isPercent ? (`PERCENT_${rewardType}` as const) : "AMOUNT"}`,
                    )}
                  </p>
                </div>
                {isPercent && (
                  <div className="flex shrink-0 flex-col gap-1">
                    <label htmlFor="referrals-example" className="text-center text-xs text-muted-foreground">
                      {t("referrals.settings.exampleLabel")}
                    </label>
                    <Input
                      className="w-28 shrink-0"
                      id="referrals-example"
                      type="number"
                      onKeyDown={blockNonIntegerKeys}
                      min={0}
                      step="1"
                      value={exampleBase[rewardType]}
                      disabled={!enabled}
                      onChange={(event) => setExampleBase((prev) => ({ ...prev, [rewardType]: event.target.value }))}
                      suffix={
                        rewardType === "POINTS"
                          ? anchorCurrency && currencySymbol(anchorCurrency)
                          : t("referrals.units.EXTRA_DAYS", { count: Number(exampleBase.EXTRA_DAYS) || 0 })
                      }
                    />
                  </div>
                )}
              </div>

              {activeLevels.map((level) => {
                const reward = rewardFor(level);
                return (
                  <div key={level} className="flex flex-col">
                    <div className="ml-[29px] h-3.5 w-0.5 bg-white/[0.12]" />
                    <div className={`${GLASS_INNER_CARD_CLASS} flex items-center gap-3 p-3.5`}>
                      <div className="flex size-8 shrink-0 items-center justify-center rounded-full border border-primary/30 bg-accent text-sm font-semibold text-primary">
                        {level}
                      </div>
                      <label htmlFor={`referrals-reward-${level}`} className="min-w-0 flex-1">
                        <span className="block text-sm font-medium text-foreground">
                          {t(`referrals.settings.preview.who.${level}`)}
                        </span>
                        <span className="block text-xs text-muted-foreground">
                          {t("referrals.settings.levelGets")}{" "}
                          <span className="font-medium text-primary">
                            +{reward} {rewardUnit(reward)}
                          </span>
                        </span>
                      </label>
                      <Input
                        className="w-28 shrink-0"
                        id={`referrals-reward-${level}`}
                        type="number"
                        onKeyDown={blockNonIntegerKeys}
                        min={1}
                        max={isPercent ? MAX_PERCENT : undefined}
                        step="1"
                        value={rewardAmounts[level]}
                        disabled={areSettingsLocked}
                        onChange={(event) =>
                          setRewardAmounts((prev) => ({ ...prev, [level]: event.target.value }))
                        }
                        aria-invalid={isLevelInvalid(level)}
                        suffix={isPercent ? t("referrals.settings.percentUnit") : rewardUnit(Number(rewardAmounts[level]) || 0)}
                      />
                    </div>
                  </div>
                );
              })}
            </div>

            {maxLevel < LEVELS.length && (
              <div className="flex items-center gap-3 rounded-2xl border border-dashed border-white/[0.12] p-3.5">
                <div className="flex size-8 shrink-0 items-center justify-center rounded-full border border-dashed border-white/[0.16] text-muted-foreground">
                  <Info className="size-4" />
                </div>
                <div className="min-w-0 flex-1">
                  <span className="block text-sm font-medium text-muted-foreground">
                    {t("referrals.settings.levelsUnusedTitle", { count: maxLevel })}
                  </span>
                  <span className="block text-xs text-muted-foreground">{t("referrals.settings.levelsUnusedHint")}</span>
                </div>
              </div>
            )}
            <div className={INNER_CARD_CLASS}>
              <div className="flex items-center justify-between gap-3">
                <span className="text-sm font-medium text-foreground">{t("referrals.settings.invitee.title")}</span>
                <Switch
                  checked={inviteeEnabled}
                  onChange={(next) => {
                    setInviteeEnabled(next);
                    if (next && Number(inviteeRewardAmount) <= 0) setInviteeRewardAmount("1");
                  }}
                  disabled={areSettingsLocked}
                />
              </div>
              {inviteeEnabled ? (
                <>
                  <OptionGroup
                    value={inviteeRewardType}
                    options={REWARD_TYPE_OPTIONS}
                    onChange={setInviteeRewardType}
                    disabled={areSettingsLocked}
                    name={(value) => t(`referrals.settings.rewardType.${value}`)}
                    describe={(value) => t(`referrals.settings.invitee.description.${value}`)}
                  />
                  <OptionGroup
                    value={inviteeRewardTrigger}
                    options={INVITEE_TRIGGER_OPTIONS}
                    onChange={setInviteeRewardTrigger}
                    disabled={areSettingsLocked}
                    name={(value) => t(`referrals.settings.invitee.trigger.${value}`)}
                    describe={(value) => t(`referrals.settings.invitee.triggerDescription.${value}`)}
                  />
                  <div className="flex items-center gap-3">
                    <div className="flex size-8 shrink-0 items-center justify-center rounded-full border border-primary/30 bg-accent text-primary">
                      <Gift className="size-4" />
                    </div>
                    <div className="min-w-0 flex-1">
                      <label htmlFor="referrals-invitee" className={SWITCH_LABEL_CLASS}>
                        {t(`referrals.settings.invitee.trigger.${inviteeRewardTrigger}`)}
                      </label>
                      <span className="block text-xs text-muted-foreground">
                        {t("referrals.settings.levelGets")}{" "}
                        <span className="font-medium text-primary">
                          +{Number(inviteeRewardAmount) || 0}{" "}
                          {t(`referrals.units.${inviteeRewardType}`, { count: Number(inviteeRewardAmount) || 0 })}
                        </span>
                      </span>
                    </div>
                    <Input
                      className="w-28 shrink-0"
                      id="referrals-invitee"
                      type="number"
                      onKeyDown={blockNonIntegerKeys}
                      min={1}
                      max={MAX_INVITEE_REWARD}
                      step="1"
                      value={inviteeRewardAmount}
                      disabled={areSettingsLocked}
                      onChange={(event) => setInviteeRewardAmount(event.target.value)}
                      aria-invalid={isInviteeInvalid}
                      suffix={t(`referrals.units.${inviteeRewardType}`, { count: Number(inviteeRewardAmount) || 0 })}
                    />
                  </div>
                </>
              ) : (
                <p className="text-xs text-muted-foreground">{t("referrals.settings.invitee.off")}</p>
              )}
            </div>
          </div>
        </div>
      </Section>

      {isResetConfirmOpen && (
        <ConfirmDialog
          title={t("referrals.settings.resetConfirmTitle")}
          message={t("referrals.settings.resetConfirmText")}
          confirmLabel={t("common.reset")}
          cancelLabel={t("common.cancel")}
          danger
          onConfirm={() => void handleReset()}
          onCancel={() => setIsResetConfirmOpen(false)}
        />
      )}
    </form>
  );
}
