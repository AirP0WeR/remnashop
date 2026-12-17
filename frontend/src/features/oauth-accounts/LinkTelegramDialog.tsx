import { ExternalLink, Loader2 } from "lucide-react";
import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import { checkTelegramLink, requestTelegramLink } from "@entities/auth/identities";
import { ApiError } from "@shared/api/http";
import { pollWhileVisible } from "@shared/lib/poll-while-visible";
import { TelegramIcon } from "@shared/ui/BrandIcons";
import { Button } from "@shared/ui/Button";
import { GLASS_DIALOG_FOOTER_CLASS } from "@shared/ui/classes";
import { DialogHeader } from "@shared/ui/glass/DialogHeader";
import { Modal } from "@shared/ui/Modal";
import { useModalClose } from "@shared/ui/modal-hooks";

import { LinkError } from "./LinkError";

const POLL_INTERVAL_MS = 2000;

interface LinkTelegramDialogProps {
  onLinked: () => void;
  onClose: () => void;
}

export function LinkTelegramDialog({ onLinked, onClose }: LinkTelegramDialogProps) {
  return (
    <Modal onClose={onClose} size="sm">
      <LinkTelegramDialogBody onLinked={onLinked} />
    </Modal>
  );
}

/** The bot asks the Telegram account to confirm; this tab polls and finishes the link. */
function LinkTelegramDialogBody({ onLinked }: Pick<LinkTelegramDialogProps, "onLinked">) {
  const { t } = useTranslation();
  const close = useModalClose();
  const [attempt, setAttempt] = useState(0);
  const [botUrl, setBotUrl] = useState<string | null>(null);
  const [error, setError] = useState<unknown>(null);

  useEffect(() => {
    let isActive = true;
    let isChecking = false;
    let stopPolling = () => {};

    const fail = (err: unknown) => {
      if (!isActive) return;
      stopPolling();
      setError(err);
    };

    requestTelegramLink().then(({ bot_url, token }) => {
      if (!isActive) return;
      setBotUrl(bot_url);
      stopPolling = pollWhileVisible(() => {
        // the answer is spent once read: two checks at once would fail the second
        if (isChecking) return;
        isChecking = true;
        checkTelegramLink(token)
          .then(({ result }) => {
            if (!isActive || !result) return;
            stopPolling();
            onLinked();
            close();
          })
          .catch((err: unknown) => {
            // a lost connection, a limit or a restart: the next check tries again
            if (err instanceof ApiError && err.status < 500 && err.status !== 429) fail(err);
          })
          .finally(() => {
            isChecking = false;
          });
      }, POLL_INTERVAL_MS);
    }, fail);

    return () => {
      isActive = false;
      stopPolling();
    };
    // one request per attempt; the callbacks are read when it's answered
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [attempt]);

  const retry = () => {
    setError(null);
    setBotUrl(null);
    setAttempt((value) => value + 1);
  };

  return (
    <>
      <DialogHeader icon={TelegramIcon} title={t("profile.oauthAccounts.linkTelegram.title")} />
      <div className="flex flex-col gap-3 p-4">
        {error ? (
          <LinkError error={error} kind="telegram" />
        ) : (
          <>
            <p className="text-sm leading-relaxed text-foreground/80">{t("profile.oauthAccounts.linkTelegram.text")}</p>
            <div className="flex items-center gap-2 text-sm text-muted-foreground">
              <Loader2 className="size-4 shrink-0 animate-spin" />
              {t("profile.oauthAccounts.linkTelegram.waiting")}
            </div>
          </>
        )}
      </div>
      <div className={`${GLASS_DIALOG_FOOTER_CLASS} shrink-0 justify-end`}>
        <Button variant="glass" onClick={close}>
          {t("common.cancel")}
        </Button>
        {error ? (
          <Button variant="glassAccent" onClick={retry}>
            {t("profile.oauthAccounts.linkTelegram.retry")}
          </Button>
        ) : (
          <Button
            variant="glassAccent"
            icon={ExternalLink}
            disabled={botUrl === null}
            onClick={() => botUrl && window.open(botUrl, "_blank", "noopener")}
          >
            {t("profile.oauthAccounts.linkTelegram.openBot")}
          </Button>
        )}
      </div>
    </>
  );
}
