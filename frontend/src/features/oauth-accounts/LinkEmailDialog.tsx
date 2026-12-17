import { Mail } from "lucide-react";
import { useEffect, useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";

import { sendEmailLinkCode, verifyEmailLinkCode } from "@entities/auth/identities";
import type { SupportedLanguage } from "@shared/i18n";
import { Button } from "@shared/ui/Button";
import { GLASS_DIALOG_FOOTER_CLASS, GLASS_DIALOG_PAD_CLASS } from "@shared/ui/classes";
import { DialogCard } from "@shared/ui/glass/DialogCard";
import { DialogHeader } from "@shared/ui/glass/DialogHeader";
import { Field } from "@shared/ui/glass/Field";
import { Input } from "@shared/ui/glass/Input";
import { Modal } from "@shared/ui/Modal";
import { useModalClose } from "@shared/ui/modal-hooks";

import { getErrorMessage } from "@shared/api/http";

import { isTakenError, LinkError } from "./LinkError";

const RESEND_SECONDS = 60;
const CODE_LENGTH = 6;

interface LinkEmailDialogProps {
  onLinked: () => void;
  onClose: () => void;
}

export function LinkEmailDialog({ onLinked, onClose }: LinkEmailDialogProps) {
  return (
    <Modal onClose={onClose} size="sm">
      <LinkEmailDialogBody onLinked={onLinked} />
    </Modal>
  );
}

/** The address, then the 6-digit code sent to it. */
function LinkEmailDialogBody({ onLinked }: Pick<LinkEmailDialogProps, "onLinked">) {
  const { t, i18n } = useTranslation();
  const close = useModalClose();
  const [step, setStep] = useState<"email" | "code">("email");
  const [email, setEmail] = useState("");
  const [code, setCode] = useState("");
  const [cooldown, setCooldown] = useState(0);
  const [pending, setPending] = useState<"send" | "verify" | null>(null);
  const [error, setError] = useState<unknown>(null);

  useEffect(() => {
    if (cooldown <= 0) return;
    const timer = setTimeout(() => setCooldown((seconds) => seconds - 1), 1000);
    return () => clearTimeout(timer);
  }, [cooldown]);

  const send = async () => {
    setPending("send");
    setError(null);
    try {
      await sendEmailLinkCode(email.trim(), i18n.language as SupportedLanguage);
      setCode("");
      setStep("code");
      setCooldown(RESEND_SECONDS);
    } catch (err) {
      setError(err);
    } finally {
      setPending(null);
    }
  };

  const verify = async () => {
    setPending("verify");
    setError(null);
    try {
      await verifyEmailLinkCode(email.trim(), code);
      onLinked();
      close();
    } catch (err) {
      setError(err);
      setPending(null);
    }
  };

  const handleSubmit = (event: FormEvent) => {
    event.preventDefault();
    void (step === "email" ? send() : verify());
  };

  // a refused address or code is said under its field; a taken one needs the whole explanation
  const fieldError = error !== null && !isTakenError(error) ? getErrorMessage(error, t("common.errors.generic")) : undefined;
  const resendHint =
    cooldown > 0 ? (
      t("profile.oauthAccounts.linkEmail.resendIn", { seconds: cooldown })
    ) : (
      <button type="button" className="text-primary hover:underline disabled:opacity-50" disabled={pending !== null} onClick={() => void send()}>
        {t("profile.oauthAccounts.linkEmail.resend")}
      </button>
    );

  const changeEmail = () => {
    setStep("email");
    setError(null);
  };

  return (
    <>
      <DialogHeader icon={Mail} title={t("profile.oauthAccounts.linkEmail.title")} />
      <form onSubmit={handleSubmit} className="flex min-h-0 flex-1 flex-col">
        <div className={`flex flex-col gap-3 ${GLASS_DIALOG_PAD_CLASS}`}>
          <DialogCard variant="form">
            {step === "email" ? (
              <Field
                label={t("profile.oauthAccounts.linkEmail.address")}
                htmlFor="link-email"
                hint={t("profile.oauthAccounts.linkEmail.addressHint")}
                error={fieldError}
                required
              >
                <Input
                  key="email"
                  id="link-email"
                  type="email"
                  autoComplete="email"
                  maxLength={255}
                  value={email}
                  aria-invalid={fieldError !== undefined}
                  onChange={(event) => {
                    setEmail(event.target.value);
                    setError(null);
                  }}
                  autoFocus
                />
              </Field>
            ) : (
              <>
                <p className="text-sm leading-relaxed text-foreground/80">{t("profile.oauthAccounts.linkEmail.sent", { email: email.trim() })}</p>
                <Field
                  label={t("profile.oauthAccounts.linkEmail.code")}
                  htmlFor="link-email-code"
                  hint={resendHint}
                  error={fieldError}
                  required
                >
                  <Input
                    key="code"
                    id="link-email-code"
                    inputMode="numeric"
                    autoComplete="one-time-code"
                    value={code}
                    aria-invalid={fieldError !== undefined}
                    onChange={(event) => {
                      setCode(event.target.value.replace(/\D/g, "").slice(0, CODE_LENGTH));
                      setError(null);
                    }}
                    autoFocus
                  />
                </Field>
              </>
            )}
            {isTakenError(error) && <LinkError error={error} kind="email" />}
          </DialogCard>
        </div>
        <div className={`${GLASS_DIALOG_FOOTER_CLASS} shrink-0 justify-end`}>
          <Button variant="glass" onClick={step === "email" ? close : changeEmail}>
            {step === "email" ? t("common.cancel") : t("profile.oauthAccounts.linkEmail.change")}
          </Button>
          <Button
            variant="glassAccent"
            type="submit"
            isLoading={pending === (step === "email" ? "send" : "verify")}
            disabled={pending !== null || (step === "code" && code.length < CODE_LENGTH)}
          >
            {step === "email" ? t("profile.oauthAccounts.linkEmail.send") : t("profile.oauthAccounts.linkEmail.confirm")}
          </Button>
        </div>
      </form>
    </>
  );
}
