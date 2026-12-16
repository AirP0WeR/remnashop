import { Check } from "lucide-react";
import { useTranslation } from "react-i18next";

import type { BackupKind } from "@entities/backups/api";
import { BACKUP_KINDS, KIND_ICON } from "@pages/backups/kinds";
import { IconCircle } from "@shared/ui/glass/IconCircle";
import { Pressable } from "@shared/ui/Pressable";

export function BackupKindPicker({
  selected,
  onSelect,
  disabled,
  multiple = false,
}: {
  selected: readonly BackupKind[];
  onSelect: (kind: BackupKind) => void;
  disabled?: boolean;
  /** a checkbox on each tile: any number may be on */
  multiple?: boolean;
}) {
  const { t } = useTranslation();

  return (
    <div className="grid auto-rows-fr gap-2 sm:grid-cols-2">
      {BACKUP_KINDS.map((kind) => {
        const isActive = selected.includes(kind);
        return (
          <Pressable
            key={kind}
            disabled={disabled}
            onClick={() => onSelect(kind)}
            className={`flex items-start gap-3 rounded-xl border p-3 text-left transition-colors disabled:cursor-not-allowed disabled:opacity-50 ${
              isActive
                ? "border-primary/45 bg-primary/[0.07]"
                : "border-white/[0.08] bg-white/[0.03] enabled:hover:bg-white/[0.06]"
            }`}
          >
            <IconCircle icon={KIND_ICON[kind]} />
            <div className="flex min-w-0 flex-col gap-0.5">
              <span className="text-sm font-medium text-foreground">{t(`backups.kind.${kind}`)}</span>
              <span className="text-xs text-muted-foreground">{t(`backups.kindDescription.${kind}`)}</span>
            </div>
            {multiple && (
              <span
                className={`ml-auto flex size-5 shrink-0 items-center justify-center rounded-md border transition-colors ${
                  isActive ? "border-primary bg-primary text-primary-foreground" : "border-white/20"
                }`}
              >
                {isActive && <Check className="size-3.5" strokeWidth={3} />}
              </span>
            )}
          </Pressable>
        );
      })}
    </div>
  );
}
