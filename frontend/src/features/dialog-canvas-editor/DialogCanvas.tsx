import { Plus } from "lucide-react";
import { useTranslation } from "react-i18next";

import type { DialogButtonItem, DialogWindow } from "@entities/dialogs/api";
import { BannerMedia } from "@features/dialog-canvas-editor/BannerMedia";
import type { Selection } from "@features/dialog-canvas-editor/DialogCanvasEditor";
import { ButtonGrid } from "@features/dialog-canvas-editor/ButtonGrid";
import { resolveSelects } from "@features/dialog-canvas-editor/fluent-select";
import { TelegramHtml } from "@features/dialog-canvas-editor/TelegramHtml";
import type { ShownBanner } from "@features/dialog-canvas-editor/WindowInspector";
import { Pressable } from "@shared/ui/Pressable";

interface DialogCanvasProps {
  window: DialogWindow;
  buttons: DialogButtonItem[];
  textByKey: Record<string, string>;
  banner: ShownBanner | null;
  selection: Selection | null;
  /** null: the window itself */
  onSelect: (selection: Selection | null) => void;
  canEditButtons: boolean;
  onReorderButtons: (next: DialogButtonItem[]) => void;
  /** set: a dashed "add a button" under the keyboard */
  onAddButton?: () => void;
}

export function DialogCanvas({
  window,
  buttons,
  textByKey,
  banner,
  selection,
  onSelect,
  canEditButtons,
  onReorderButtons,
  onAddButton,
}: DialogCanvasProps) {
  const { t } = useTranslation();

  return (
    // a chat backdrop under the message, the way the bot shows it
    <div className="glass-well flex w-full flex-col items-center rounded-2xl bg-[radial-gradient(circle_at_30%_20%,rgb(96_165_250/0.10),transparent_60%)] px-4 py-6">
      <div className="flex w-full max-w-sm flex-col gap-1.5">
        <div
          className={`overflow-hidden rounded-2xl rounded-bl-md border border-tint/[0.08] bg-tint/[0.06] shadow-lg ${
            window.is_enabled ? "" : "opacity-60"
          }`}
        >
          {/* whatever was uploaded shows whole, in its own ratio, the way Telegram sends it */}
          {banner && (
            <Pressable as="div" onClick={() => onSelect(null)} className="cursor-pointer transition-opacity hover:opacity-90">
              <BannerMedia url={banner.url} isVideo={banner.isVideo} className="block w-full" />
            </Pressable>
          )}
          <Pressable
            as="div"
            onClick={() => onSelect({ kind: "text" })}
            className={`m-1 cursor-pointer whitespace-pre-line rounded-xl px-2.5 py-2 text-sm leading-relaxed text-foreground transition-colors ${
              selection?.kind === "text" ? "bg-primary/10 ring-1 ring-inset ring-primary" : "hover:bg-tint/[0.05]"
            }`}
          >
            {window.text_keys[0] && textByKey[window.text_keys[0]] ? (
              <TelegramHtml value={resolveSelects(textByKey[window.text_keys[0]])} />
            ) : (
              <span className="text-muted-foreground">{t("dialogs.canvas.noText")}</span>
            )}
          </Pressable>
        </div>
        <ButtonGrid
          buttons={buttons}
          textByKey={textByKey}
          selection={selection}
          onSelect={onSelect}
          emptyLabel={t("dialogs.canvas.emptyButtons")}
          canEdit={canEditButtons}
          onReorder={onReorderButtons}
        />
        {onAddButton && (
          <Pressable
            type="button"
            onClick={onAddButton}
            className="flex h-10 items-center justify-center gap-1.5 rounded-xl border border-dashed border-tint/[0.14] text-sm text-muted-foreground transition-colors hover:bg-tint/[0.04] hover:text-foreground"
          >
            <Plus className="size-3.5" />
            {t("dialogs.inspector.buttonAdd")}
          </Pressable>
        )}
      </div>
    </div>
  );
}
