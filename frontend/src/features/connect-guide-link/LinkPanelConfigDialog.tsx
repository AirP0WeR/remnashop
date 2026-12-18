import { Check, Link } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import {
  linkConnectGuide,
  listPanelConfigs,
  type ConnectGuideDetail,
  type ConnectGuideSummary,
  type LinkedConnectGuide,
} from "@entities/connect-guide/api";
import { getErrorMessage } from "@shared/api/http";
import { toast } from "@shared/lib/toast";
import { useAsyncResource } from "@shared/lib/use-async-resource";
import { Button } from "@shared/ui/Button";
import { GLASS_DIALOG_BODY_CLASS, GLASS_DIALOG_FOOTER_CLASS } from "@shared/ui/classes";
import { DialogHeader } from "@shared/ui/glass/DialogHeader";
import { EmptyState, ErrorState } from "@shared/ui/glass/EmptyState";
import { Modal } from "@shared/ui/Modal";
import { useModalClose } from "@shared/ui/modal-hooks";
import { Pressable } from "@shared/ui/Pressable";
import { Spinner } from "@shared/ui/Spinner";

interface LinkPanelConfigDialogProps {
  /** names the guide an already linked config belongs to */
  guides: ConnectGuideSummary[];
  onLinked: (guide: ConnectGuideDetail) => void;
  onClose: () => void;
}

export function LinkPanelConfigDialog({ guides, onLinked, onClose }: LinkPanelConfigDialogProps) {
  return (
    <Modal onClose={onClose} size="md" scrollable>
      <LinkPanelConfigDialogBody guides={guides} onLinked={onLinked} />
    </Modal>
  );
}

function LinkPanelConfigDialogBody({ guides, onLinked }: Pick<LinkPanelConfigDialogProps, "guides" | "onLinked">) {
  const { t } = useTranslation();
  const close = useModalClose();
  const [state] = useAsyncResource(listPanelConfigs);
  const [selected, setSelected] = useState<string | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [skipped, setSkipped] = useState<LinkedConnectGuide["skipped"]>([]);

  const skippedLabel = (item: LinkedConnectGuide["skipped"][number]) =>
    [
      t(`connectGuide.platforms.${item.platform}`),
      item.app,
      item.step === null ? null : t("connectGuide.skippedStep", { n: item.step }),
      item.button === null ? null : t("connectGuide.skippedButton", { n: item.button }),
    ]
      .filter(Boolean)
      .join(" / ");

  const handleLink = async () => {
    if (selected === null) return;
    setIsSubmitting(true);
    try {
      const result = await linkConnectGuide({ panel_config_uuid: selected });
      onLinked(result.guide);
      toast.success(t("connectGuide.linked"));
      if (result.skipped.length === 0) close();
      else setSkipped(result.skipped);
    } catch (err) {
      toast.error(getErrorMessage(err, t("connectGuide.linkError")));
    } finally {
      setIsSubmitting(false);
    }
  };

  if (skipped.length > 0) {
    return (
      <>
        <DialogHeader icon={Link} warning title={t("connectGuide.skippedTitle")} />
        <div className={`${GLASS_DIALOG_BODY_CLASS} flex flex-col gap-2`}>
          <p className="text-sm text-foreground/80">{t("connectGuide.skippedText")}</p>
          {skipped.map((item, index) => (
            <div key={index} className="flex flex-wrap items-center justify-between gap-x-3 gap-y-0.5 px-1 py-1">
              <span className="min-w-0 font-mono text-xs text-foreground">{skippedLabel(item)}</span>
              <span className="text-xs text-warning">{t(`connectGuide.skipReasons.${item.reason}`)}</span>
            </div>
          ))}
        </div>
        <div className={`${GLASS_DIALOG_FOOTER_CLASS} shrink-0 justify-end`}>
          <Button variant="glassAccent" onClick={close}>
            {t("connectGuide.skippedOk")}
          </Button>
        </div>
      </>
    );
  }

  return (
    <>
      <DialogHeader icon={Link} title={t("connectGuide.linkTitle")} />
      <div className={`${GLASS_DIALOG_BODY_CLASS} flex flex-col gap-1`}>
        <p className="px-1 pb-2 text-sm text-foreground/80">{t("connectGuide.linkText")}</p>
        {state.kind === "loading" && <Spinner size="card" />}
        {state.kind === "error" && <ErrorState text={t("common.loadError")} />}
        {state.kind === "ready" && state.data.items.length === 0 && <EmptyState text={t("connectGuide.noPanelConfigs")} />}
        {state.kind === "ready" &&
          state.data.items.map((config) => {
            const linkedTo = config.linked_guide_id === null ? null : guides.find((g) => g.id === config.linked_guide_id);
            const isSelected = selected === config.uuid;
            return (
              <Pressable
                key={config.uuid}
                type="button"
                disabled={config.linked_guide_id !== null}
                onClick={() => setSelected(config.uuid)}
                className={`flex h-11 items-center gap-3 rounded-full px-3.5 text-left text-sm font-medium transition-colors disabled:cursor-not-allowed disabled:opacity-50 ${
                  isSelected ? "bg-accent text-primary" : "text-foreground/90 hover:bg-tint/[0.04]"
                }`}
              >
                <span className="min-w-0 flex-1 truncate">{config.name}</span>
                {config.linked_guide_id !== null && (
                  <span className="shrink-0 text-xs text-muted-foreground">
                    {linkedTo ? t("connectGuide.alreadyLinkedTo", { name: linkedTo.name }) : t("connectGuide.alreadyLinked")}
                  </span>
                )}
                {isSelected && <Check className="size-4 shrink-0" />}
              </Pressable>
            );
          })}
      </div>
      <div className={`${GLASS_DIALOG_FOOTER_CLASS} shrink-0 justify-end`}>
        <Button variant="glass" onClick={close}>
          {t("common.cancel")}
        </Button>
        <Button
          variant="glassAccent"
          disabled={selected === null}
          isLoading={isSubmitting}
          onClick={() => void handleLink()}
        >
          {t("connectGuide.linkButton")}
        </Button>
      </div>
    </>
  );
}
