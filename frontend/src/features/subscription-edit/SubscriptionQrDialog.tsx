import { Copy, QrCode } from "lucide-react";
import QRCode from "qrcode";
import { useEffect, useId, useState } from "react";
import { useTranslation } from "react-i18next";

import { toast } from "@shared/lib/toast";
import { DialogHeader } from "@shared/ui/glass/DialogHeader";
import { CopyInput } from "@shared/ui/glass/Input";
import { Modal } from "@shared/ui/Modal";
import { Pressable } from "@shared/ui/Pressable";

export function SubscriptionQrDialog({ url, onClose }: { url: string; onClose: () => void }) {
  const { t } = useTranslation();
  const id = useId();
  // null = not rendered yet, "" = the library refused the value
  const [svg, setSvg] = useState<string | null>(null);

  useEffect(() => {
    let stale = false;
    QRCode.toString(url, { type: "svg", margin: 1 }).then(
      (markup) => !stale && setSvg(markup),
      () => !stale && setSvg(""),
    );
    return () => {
      stale = true;
    };
  }, [url]);

  const copyImage = () => {
    // missing on plain HTTP
    if (!navigator.clipboard) {
      toast.error(t("subscriptions.actions.qrCopyFailed"));
      return;
    }
    // a promise, not an awaited blob: Safari allows the write only within the click itself
    const png = QRCode.toDataURL(url, { margin: 1, width: 512 }).then(async (data) => (await fetch(data)).blob());
    navigator.clipboard.write([new ClipboardItem({ "image/png": png })]).then(
      () => toast.success(t("subscriptions.actions.qrCopied")),
      () => toast.error(t("subscriptions.actions.qrCopyFailed")),
    );
  };

  return (
    <Modal onClose={onClose} size="sm">
      <DialogHeader icon={QrCode} title={t("subscriptions.actions.qrTitle")} />
      <div className="flex flex-col gap-3 p-3">
        {svg === "" ? (
          <p className="text-sm leading-relaxed text-foreground/80">{t("subscriptions.actions.qrFailed")}</p>
        ) : (
          <Pressable
            onClick={copyImage}
            disabled={!svg}
            className="group relative aspect-square w-full overflow-hidden rounded-xl bg-white p-2"
          >
            {/* the markup comes from the library, built from our own subscription URL */}
            <div className="size-full [&>svg]:size-full" dangerouslySetInnerHTML={{ __html: svg ?? "" }} />
            <span className="absolute inset-0 flex items-center justify-center bg-black/40 opacity-0 transition-opacity group-hover:opacity-100">
              <span className="flex items-center gap-2 rounded-full bg-black/70 px-3.5 py-2 text-sm font-medium text-white">
                <Copy className="size-4" />
                {t("subscriptions.actions.qrCopy")}
              </span>
            </span>
          </Pressable>
        )}
        <CopyInput id={id} value={url} />
      </div>
    </Modal>
  );
}
