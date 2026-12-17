import { Archive, Clock, Database, FileArchive, HardDrive, Play, ShieldCheck, TriangleAlert } from "lucide-react";
import { useState } from "react";
import type { FormEvent } from "react";
import { useTranslation } from "react-i18next";

import { createBackupRun } from "@entities/backups/api";
import type { BackupKind, BackupRun, BackupSettings, BackupStats, UpdateBackupSettingsRequest } from "@entities/backups/api";
import { usePermissions } from "@entities/user/use-current-user";
import { BACKUP_KINDS, KIND_ICON } from "@pages/backups/kinds";
import { getErrorMessage } from "@shared/api/http";
import { formatBytes } from "@shared/lib/format";
import { blockNonIntegerKeys, parseRequiredInt } from "@shared/lib/number-input";
import { formatDateTime, formatRelative } from "@shared/lib/relative-time";
import { toast } from "@shared/lib/toast";
import type { AsyncState } from "@shared/lib/use-async-resource";
import { ActionMenu } from "@shared/ui/ActionMenu";
import { Button } from "@shared/ui/Button";
import { GLASS_INNER_CARD_CLASS } from "@shared/ui/classes";
import { ConfirmDialog } from "@shared/ui/ConfirmDialog";
import { FieldHint } from "@shared/ui/FieldHint";
import { ErrorState } from "@shared/ui/glass/EmptyState";
import { Field } from "@shared/ui/glass/Field";
import { Input } from "@shared/ui/glass/Input";
import { Section } from "@shared/ui/glass/Section";
import { StatusSwitch } from "@shared/ui/glass/StatusSwitch";
import { KpiTile } from "@shared/ui/KpiTile";
import { PillTabs } from "@shared/ui/PillTabs";
import { SaveFooter } from "@shared/ui/SaveFooter";
import { Spinner } from "@shared/ui/Spinner";

const MAX_INTERVAL_HOURS = 8760;
const MAX_FILES = 365;
const INNER_CARD_CLASS = `gap-3 p-3.5 ${GLASS_INNER_CARD_CLASS}`;
const INTERVAL_PRESETS = [1, 3, 6, 12, 24, 48, 72];
const MAX_FILES_PRESETS = [3, 5, 7, 10, 14, 30, 60];

function PresetButtons({
  values,
  current,
  onPick,
  format,
  disabled,
}: {
  values: number[];
  current: string;
  onPick: (value: string) => void;
  format: (value: number) => string;
  disabled: boolean;
}) {
  return (
    <PillTabs
      items={values.map((value) => ({ key: String(value), label: format(value) }))}
      activeKey={current}
      onSelect={onPick}
      disabled={disabled}
    />
  );
}

interface BackupsCardProps {
  stats: BackupStats | null;
  onRunStarted: (run: BackupRun) => void;
  settingsState: AsyncState<BackupSettings | null>;
  enabled: boolean;
  onEnabledChange: (enabled: boolean) => void;
  onSave: (patch: UpdateBackupSettingsRequest) => Promise<boolean>;
  onReset: () => Promise<boolean>;
  busy: boolean;
  saving: boolean;
  resetting: boolean;
}

export function BackupsCard({
  stats,
  onRunStarted,
  settingsState,
  enabled,
  onEnabledChange,
  onSave,
  onReset,
  busy,
  saving,
  resetting,
}: BackupsCardProps) {
  const { t, i18n } = useTranslation();
  const [draftIntervalHours, setIntervalHours] = useState<string | null>(null);
  const [draftMaxFiles, setMaxFiles] = useState<string | null>(null);
  const [isResetConfirmOpen, setIsResetConfirmOpen] = useState(false);
  const [runningKind, setRunningKind] = useState<BackupKind | null>(null);

  const permissions = usePermissions();
  const canManageSettings = permissions.includes("BACKUPS_SETTINGS_MANAGE");
  const canResetSettings = permissions.includes("BACKUPS_SETTINGS_RESET");
  const canViewStats = permissions.includes("BACKUPS_VIEW");
  const canCreateRun = permissions.includes("BACKUPS_RUN_CREATE");

  const saved = settingsState.kind === "ready" ? settingsState.data : null;
  const intervalHours = draftIntervalHours ?? String(saved?.interval_hours ?? 24);
  const maxFiles = draftMaxFiles ?? String(saved?.max_files ?? 7);
  const canEditSchedule = canManageSettings && !busy;

  const handleSaveSettings = async (event: FormEvent) => {
    event.preventDefault();
    if (!canEditSchedule || !dirty || isIntervalTooHigh || isMaxFilesTooHigh) return;

    const parsedIntervalHours = parseRequiredInt(intervalHours, 1);
    const parsedMaxFiles = parseRequiredInt(maxFiles, 1);
    if (parsedIntervalHours === undefined || parsedMaxFiles === undefined) {
      toast.error(t("errors.invalidNumber"));
      return;
    }

    if (await onSave({ enabled, interval_hours: parsedIntervalHours, max_files: parsedMaxFiles })) {
      setIntervalHours(null);
      setMaxFiles(null);
    }
  };

  const handleRunNow = async (kind: BackupKind) => {
    setRunningKind(kind);
    try {
      const run = await createBackupRun(kind);
      toast.success(t("backups.manual.runStarted"));
      onRunStarted(run);
    } catch (err) {
      toast.error(getErrorMessage(err, t("backups.manual.runError")));
    } finally {
      setRunningKind(null);
    }
  };

  const handleResetSettings = async () => {
    if (await onReset()) {
      setIntervalHours(null);
      setMaxFiles(null);
    }
  };

  const lastBackup = stats?.last_database_backup ?? null;
  const lastBackupAt = lastBackup === null ? null : (lastBackup.finished_at ?? lastBackup.created_at);
  const lastBackupSize = lastBackup?.size_bytes ?? null;
  const dimmed = enabled ? "" : "opacity-40";
  const isIntervalTooHigh = Number(intervalHours) > MAX_INTERVAL_HOURS;
  const isMaxFilesTooHigh = Number(maxFiles) > MAX_FILES;
  const dirty =
    saved !== null &&
    (enabled !== saved.enabled ||
      intervalHours !== String(saved.interval_hours) ||
      maxFiles !== String(saved.max_files));
  const resetButton = canResetSettings && (
    <Button variant="glassDanger" disabled={busy} isLoading={resetting} onClick={() => setIsResetConfirmOpen(true)}>
      {t("common.reset")}
    </Button>
  );

  return (
    <>
      <form onSubmit={(event) => void handleSaveSettings(event)}>
        <Section
          icon={Database}
          title={
            <>
              {t("backups.schedule.title")}
              {canCreateRun && <FieldHint text={t("backups.manual.runHint")} />}
            </>
          }
          description={t("backups.schedule.description")}
          asideFullOnPhone
          aside={
            <>
              {canCreateRun && (
                <ActionMenu
                  trigger={{ label: t("backups.manual.runNow"), icon: Play, labelOnlyOnPhone: true }}
                  items={BACKUP_KINDS.map((kind) => ({
                    label: t(`backups.kind.${kind}`),
                    icon: KIND_ICON[kind],
                    disabled: runningKind !== null,
                    onClick: () => void handleRunNow(kind),
                  }))}
                />
              )}
              {saved !== null && (
                <StatusSwitch
                  fillOnPhone
                  checked={enabled}
                  onChange={onEnabledChange}
                  saved={saved.enabled}
                  disabled={!canEditSchedule}
                  label={saved.enabled ? t("backups.schedule.badgeOn") : t("backups.schedule.badgeOff")}
                />
              )}
            </>
          }
          footer={
            saved !== null &&
            (canManageSettings ? (
              <SaveFooter dirty={dirty} saving={saving}
                disabled={busy || isIntervalTooHigh || isMaxFilesTooHigh} beside={resetButton} />
            ) : (
              resetButton && <div className="mt-4 flex items-center gap-3">{resetButton}</div>
            ))
          }
        >
          {settingsState.kind === "loading" && <Spinner size="card" />}
          {settingsState.kind === "error" && <ErrorState text={t("common.loadError")} />}
          <div
            className={`mt-4 grid gap-3 ${
              saved !== null && canViewStats && stats !== null ? "lg:grid-cols-[minmax(0,2fr)_minmax(0,3fr)]" : ""
            }`}
          >
            {saved !== null && (
              <div className={`flex min-w-0 flex-col ${INNER_CARD_CLASS}`}>
                <div className={`flex flex-col gap-3 transition-opacity ${dimmed}`}>
                  <div>
                    <Field
                      label={t("backups.schedule.intervalLabel")}
                      htmlFor="backups-interval"
                      info={t("backups.schedule.intervalHint")}
                      error={isIntervalTooHigh ? t("errors.validation.max", { max: MAX_INTERVAL_HOURS }) : null}
                    >
                      <div className="flex flex-col gap-1.5">
                        <Input
                          id="backups-interval"
                          type="number"
                          onKeyDown={blockNonIntegerKeys}
                          min={1}
                          step="1"
                          max={MAX_INTERVAL_HOURS}
                          aria-invalid={isIntervalTooHigh}
                          value={intervalHours}
                          onChange={(event) => setIntervalHours(event.target.value)}
                          disabled={!canEditSchedule || !enabled}
                        />
                        {canManageSettings && (
                          <PresetButtons
                            values={INTERVAL_PRESETS}
                            current={intervalHours}
                            onPick={setIntervalHours}
                            format={String}
                            disabled={!canEditSchedule || !enabled}
                          />
                        )}
                      </div>
                    </Field>
                  </div>
                  <div>
                    <Field
                      label={t("backups.schedule.maxFilesLabel")}
                      htmlFor="backups-max-files"
                      info={t("backups.schedule.maxFilesHint")}
                      error={isMaxFilesTooHigh ? t("errors.validation.max", { max: MAX_FILES }) : null}
                    >
                      <div className="flex flex-col gap-1.5">
                        <Input
                          id="backups-max-files"
                          type="number"
                          onKeyDown={blockNonIntegerKeys}
                          min={1}
                          step="1"
                          max={MAX_FILES}
                          aria-invalid={isMaxFilesTooHigh}
                          value={maxFiles}
                          onChange={(event) => setMaxFiles(event.target.value)}
                          disabled={!canEditSchedule || !enabled}
                        />
                        {canManageSettings && (
                          <PresetButtons
                            values={MAX_FILES_PRESETS}
                            current={maxFiles}
                            onPick={setMaxFiles}
                            format={String}
                            disabled={!canEditSchedule || !enabled}
                          />
                        )}
                      </div>
                    </Field>
                  </div>
                </div>
              </div>
            )}

            {canViewStats && stats !== null && (
              <div className="grid min-w-0 grid-cols-2 gap-3 sm:grid-cols-3">
                <KpiTile
                  glass
                  icon={Clock}
                  label={t("backups.schedule.nextRun")}
                  value={stats.next_run_at === null ? "—" : formatRelative(stats.next_run_at, i18n.language, "short")}
                  hint={stats.next_run_at === null ? undefined : formatDateTime(stats.next_run_at, i18n.language)}
                />
                <KpiTile
                  glass
                  icon={ShieldCheck}
                  label={t("backups.schedule.lastBackup")}
                  value={lastBackupAt === null ? "—" : formatRelative(lastBackupAt, i18n.language, "short")}
                  hint={lastBackupAt === null ? undefined : formatDateTime(lastBackupAt, i18n.language)}
                />
                <KpiTile
                  glass
                  icon={FileArchive}
                  label={t("backups.schedule.lastBackupSize")}
                  value={lastBackupSize === null ? "—" : formatBytes(lastBackupSize, i18n.language)}
                  hint={t("backups.schedule.lastBackupSizeHint")}
                />
                <KpiTile
                  glass
                  icon={Archive}
                  label={t("backups.manual.statCompleted")}
                  value={stats.completed_count.toLocaleString(i18n.language)}
                />
                <KpiTile
                  glass
                  icon={HardDrive}
                  label={t("backups.manual.statSize")}
                  value={formatBytes(stats.total_size_bytes, i18n.language)}
                />
                <KpiTile
                  glass
                  icon={TriangleAlert}
                  label={t("backups.manual.statFailed")}
                  value={stats.failed_count.toLocaleString(i18n.language)}
                  hint={t("backups.manual.statFailedHint")}
                />
              </div>
            )}
          </div>
        </Section>
      </form>

      {isResetConfirmOpen && (
        <ConfirmDialog
          title={t("backups.schedule.resetConfirmTitle")}
          message={t("backups.schedule.resetConfirmMessage")}
          confirmLabel={t("common.reset")}
          cancelLabel={t("common.cancel")}
          danger
          onConfirm={() => {
            setIsResetConfirmOpen(false);
            void handleResetSettings();
          }}
          onCancel={() => setIsResetConfirmOpen(false)}
        />
      )}
    </>
  );
}
