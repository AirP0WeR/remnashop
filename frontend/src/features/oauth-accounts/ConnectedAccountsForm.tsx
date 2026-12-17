import { EYEBROW_CLASS, GLASS_DIALOG_FOOTER_CLASS, GLASS_DIALOG_PAD_CLASS } from "@shared/ui/classes";
import { startRegistration } from "@simplewebauthn/browser";
import { Fingerprint, KeyRound, Link2, Mail, Pencil, Trash2 } from "lucide-react";
import { useEffect, useRef, useState, type ComponentType, type FormEvent, type ReactNode } from "react";
import { useTranslation } from "react-i18next";

import { getAuthStatus } from "@entities/auth/api";
import { getStaffIdentities, unlinkEmail, type StaffIdentities, type StaffIdentity } from "@entities/auth/identities";
import {
  disconnectOAuth,
  getOAuthConnectAuthorizeUrl,
  listConnectedAccounts,
  type OAuthIdentity,
  type OAuthProvider,
} from "@entities/auth/oauth";
import {
  deletePasskey,
  getPasskeyRegistrationOptions,
  getPasskeys,
  renamePasskey,
  verifyPasskeyRegistration,
  type Passkey,
} from "@entities/auth/passkeys";
import { getErrorMessage } from "@shared/api/http";
import { isHttpsUrl } from "@shared/lib/external-links";
import { setOAuthFlow } from "@shared/lib/oauth-flow";
import { toast } from "@shared/lib/toast";
import { useAsyncResource } from "@shared/lib/use-async-resource";
import { GithubIcon, GoogleIcon, TelegramIcon, YandexIcon } from "@shared/ui/BrandIcons";
import { DialogCard } from "@shared/ui/glass/DialogCard";
import { DialogHeader } from "@shared/ui/glass/DialogHeader";
import { EmptyState, ErrorState } from "@shared/ui/glass/EmptyState";
import { Field } from "@shared/ui/glass/Field";
import { Input } from "@shared/ui/glass/Input";
import { Row } from "@shared/ui/glass/Row";
import { Section, SectionRows } from "@shared/ui/glass/Section";
import { IconButton } from "@shared/ui/IconButton";
import { Modal } from "@shared/ui/Modal";
import { useModalClose } from "@shared/ui/modal-hooks";
import { Spinner } from "@shared/ui/Spinner";
import { Button } from "@shared/ui/Button";
import { formatDate } from "@shared/lib/relative-time";
import { ConfirmDialog } from "@shared/ui/ConfirmDialog";

import { LinkEmailDialog } from "./LinkEmailDialog";
import { LinkTelegramDialog } from "./LinkTelegramDialog";

// Telegram comes with the staff identities: they say how it links and where it sits
const PROVIDERS: OAuthProvider[] = ["github", "oidc"];

const PROVIDER_ICONS: Record<OAuthProvider, ComponentType<{ className?: string }>> = {
  github: GithubIcon,
  telegram: TelegramIcon,
  oidc: KeyRound,
};

const IDENTITY_ICONS: Record<StaffIdentity["kind"], ComponentType<{ className?: string }>> = {
  TELEGRAM: TelegramIcon,
  EMAIL: Mail,
  GOOGLE: GoogleIcon,
  YANDEX: YandexIcon,
};

// every row's button, whatever its word
const ROW_BUTTON_CLASS = "w-29";

interface ConnectedAccountsData {
  identities: OAuthIdentity[];
  staffIdentities: StaffIdentities;
  oidcDisplayName: string | null;
  passkeys: Passkey[];
  /** providers an admin can sign in with now: only those get a row */
  usableProviders: OAuthProvider[];
  isPasskeyEnabled: boolean;
}

async function loadConnectedAccountsData(signal?: AbortSignal): Promise<ConnectedAccountsData> {
  const [identities, staffIdentities, status, passkeys] = await Promise.all([
    listConnectedAccounts(signal),
    getStaffIdentities(signal),
    getAuthStatus(signal),
    getPasskeys(signal),
  ]);
  return {
    identities,
    staffIdentities,
    oidcDisplayName: status.oidc_display_name,
    passkeys,
    usableProviders: PROVIDERS.filter((provider) => status.oauth_providers[provider]),
    isPasskeyEnabled: status.is_passkey_login_enabled,
  };
}

interface ConnectedAccountsFormProps {
  /** Telegram linked or unlinked without leaving the page */
  onTelegramChange: () => void;
}

export function ConnectedAccountsForm({ onTelegramChange }: ConnectedAccountsFormProps) {
  const { t } = useTranslation();
  const [state, reload] = useAsyncResource(loadConnectedAccountsData);
  // a successful connect keeps it set: the page is navigating away to the provider
  const [pending, setPending] = useState<string | null>(null);
  const [dialog, setDialog] = useState<"linkTelegram" | "unlinkTelegram" | "linkEmail" | null>(null);
  const [cabinetLink, setCabinetLink] = useState<{ label: string; url: string } | null>(null);
  const cabinetOpened = useRef(false);

  // Google and Yandex are linked in the cabinet's tab: back here, the rows catch up
  useEffect(() => {
    const onVisibilityChange = () => {
      if (document.visibilityState !== "visible" || !cabinetOpened.current) return;
      cabinetOpened.current = false;
      reload();
    };
    document.addEventListener("visibilitychange", onVisibilityChange);
    return () => document.removeEventListener("visibilitychange", onVisibilityChange);
  }, [reload]);

  const handleConnect = async (provider: OAuthProvider) => {
    setPending(provider);
    try {
      const { url } = await getOAuthConnectAuthorizeUrl(provider);
      if (!isHttpsUrl(url)) {
        toast.error(t("auth.errors.unsafeAuthorizationUrl"));
        setPending(null);
        return;
      }
      setOAuthFlow("connect");
      window.location.href = url;
    } catch (err) {
      toast.error(getErrorMessage(err, t("common.errors.generic")));
      setPending(null);
    }
  };

  const handleDisconnect = async (key: string, disconnect: () => Promise<void>) => {
    setPending(key);
    try {
      await disconnect();
      reload();
      if (key === "telegram") onTelegramChange();
    } catch (err) {
      toast.error(getErrorMessage(err, t("common.errors.generic")));
    } finally {
      setPending(null);
    }
  };

  const providerLabels: Record<OAuthProvider, string> = {
    github: t("profile.oauthAccounts.github"),
    telegram: t("profile.oauthAccounts.telegram"),
    oidc:
      (state.kind === "ready" && state.data.oidcDisplayName) ||
      t("profile.oauthAccounts.oidcFallback"),
  };

  const renderRow = (row: {
    id: string;
    icon: ComponentType<{ className?: string }>;
    label: string;
    description: string;
    linked: boolean;
    onConnect: () => void;
    onDisconnect: () => void;
  }) => (
    <Row key={row.id} icon={row.icon} label={row.label} description={row.description}>
      <Button
        variant={row.linked ? "glassDanger" : "glass"}
        size="sm"
        className={ROW_BUTTON_CLASS}
        onClick={row.linked ? row.onDisconnect : row.onConnect}
        isLoading={pending === row.id}
        disabled={pending !== null}
      >
        {row.linked ? t("profile.oauthAccounts.disconnect") : t("profile.oauthAccounts.connect")}
      </Button>
    </Row>
  );

  const renderProvider = (provider: OAuthProvider, identity: OAuthIdentity | undefined) =>
    renderRow({
      id: provider,
      icon: PROVIDER_ICONS[provider],
      label: providerLabels[provider],
      description: identity
        ? identity.external_login
          ? t("profile.oauthAccounts.connectedAs", { login: identity.external_login })
          : t("profile.oauthAccounts.connected")
        : t("profile.oauthAccounts.notConnected"),
      linked: identity !== undefined,
      onConnect: () => void handleConnect(provider),
      onDisconnect: () =>
        provider === "telegram" ? setDialog("unlinkTelegram") : void handleDisconnect(provider, () => disconnectOAuth(provider)),
    });

  const renderStaffIdentity = ({ kind, linked, label, link_flow }: StaffIdentity, cabinetProfileUrl: string | null) => {
    const id = kind.toLowerCase() as Lowercase<typeof kind>;
    const openCabinet = () => {
      if (cabinetProfileUrl) setCabinetLink({ label: t(`profile.oauthAccounts.${id}`), url: cabinetProfileUrl });
    };
    const actions = {
      TELEGRAM: {
        onConnect: () => (link_flow === "OAUTH" ? void handleConnect("telegram") : setDialog("linkTelegram")),
        onDisconnect: () => setDialog("unlinkTelegram"),
      },
      EMAIL: { onConnect: () => setDialog("linkEmail"), onDisconnect: () => void handleDisconnect("email", unlinkEmail) },
      GOOGLE: { onConnect: openCabinet, onDisconnect: () => void handleDisconnect("google", () => disconnectOAuth("google")) },
      YANDEX: { onConnect: openCabinet, onDisconnect: () => void handleDisconnect("yandex", () => disconnectOAuth("yandex")) },
    }[kind];
    return renderRow({
      id,
      icon: IDENTITY_ICONS[kind],
      label: t(`profile.oauthAccounts.${id}`),
      description: linked
        ? kind === "EMAIL"
          ? t("profile.oauthAccounts.emailConnectedAs", { login: label ?? "" })
          : t("profile.oauthAccounts.connectedAs", { login: label ?? "" })
        : kind === "TELEGRAM"
          ? t("profile.oauthAccounts.telegramPurpose")
          : kind === "EMAIL"
            ? t("profile.oauthAccounts.emailNotConnected")
            : t("profile.oauthAccounts.notConnected"),
      linked,
      ...actions,
    });
  };

  const data = state.kind === "ready" ? state.data : null;
  // switched off, keys already added can still be renamed or deleted
  const hasPasskeyRow = data !== null && (data.isPasskeyEnabled || data.passkeys.length > 0);
  const dashboardIdentities = data?.staffIdentities.items.filter((item) => item.dashboard_sign_in) ?? [];
  const cabinetIdentities = data?.staffIdentities.items.filter((item) => !item.dashboard_sign_in) ?? [];
  const hasDashboardGroup =
    data !== null && (data.usableProviders.length > 0 || dashboardIdentities.length > 0 || hasPasskeyRow);

  // nothing is set up: nothing to link
  if (data && !hasDashboardGroup && cabinetIdentities.length === 0) return null;

  return (
    <Section icon={Link2} title={t("profile.oauthAccounts.title")} description={t("profile.oauthAccounts.description")}>
      {state.kind === "loading" && <Spinner size="card" />}
      {state.kind === "error" && <ErrorState text={t("common.loadError")} />}
      {data && hasDashboardGroup && (
        <MethodGroup title={t("profile.oauthAccounts.dashboardGroup")} description={t("profile.oauthAccounts.dashboardGroupHint")}>
          {dashboardIdentities.map((identity) => renderStaffIdentity(identity, data.staffIdentities.cabinet_profile_url))}
          {data.usableProviders.map((provider) =>
            renderProvider(
              provider,
              data.identities.find((item) => item.provider.toLowerCase() === provider),
            ),
          )}
          {hasPasskeyRow && <PasskeyRow passkeys={data.passkeys} canAdd={data.isPasskeyEnabled} onChange={reload} />}
        </MethodGroup>
      )}
      {data && cabinetIdentities.length > 0 && (
        <MethodGroup
          title={t("profile.oauthAccounts.cabinetGroup")}
          description={t("profile.oauthAccounts.cabinetGroupHint")}
          divided={hasDashboardGroup}
        >
          {cabinetIdentities.map((identity) => renderStaffIdentity(identity, data.staffIdentities.cabinet_profile_url))}
        </MethodGroup>
      )}
      {dialog === "linkTelegram" && (
        <LinkTelegramDialog
          onLinked={() => {
            reload();
            onTelegramChange();
          }}
          onClose={() => setDialog(null)}
        />
      )}
      {dialog === "linkEmail" && <LinkEmailDialog onLinked={reload} onClose={() => setDialog(null)} />}
      {cabinetLink && (
        <ConfirmDialog
          title={t("profile.oauthAccounts.cabinetLink.title", { provider: cabinetLink.label })}
          message={t("profile.oauthAccounts.cabinetLink.text", { provider: cabinetLink.label })}
          confirmLabel={t("profile.oauthAccounts.cabinetLink.open")}
          cancelLabel={t("common.cancel")}
          onConfirm={() => {
            cabinetOpened.current = true;
            window.open(cabinetLink.url, "_blank", "noopener");
            setCabinetLink(null);
          }}
          onCancel={() => setCabinetLink(null)}
        />
      )}
      {dialog === "unlinkTelegram" && (
        <ConfirmDialog
          title={t("profile.oauthAccounts.disconnectTelegramTitle")}
          message={t("profile.oauthAccounts.disconnectTelegramWarning")}
          confirmLabel={t("profile.oauthAccounts.disconnect")}
          cancelLabel={t("common.cancel")}
          danger
          onConfirm={() => {
            setDialog(null);
            void handleDisconnect("telegram", () => disconnectOAuth("telegram"));
          }}
          onCancel={() => setDialog(null)}
        />
      )}
    </Section>
  );
}

interface MethodGroupProps {
  title: string;
  description: string;
  /** a line above, after another group */
  divided?: boolean;
  children: ReactNode;
}

function MethodGroup({ title, description, divided = false, children }: MethodGroupProps) {
  return (
    <div className={divided ? "mt-2 border-t border-white/[0.08] pt-4" : "mt-4"}>
      <div className="px-3.5 pb-1">
        <p className={EYEBROW_CLASS}>{title}</p>
        <p className="mt-0.5 text-xs text-muted-foreground">{description}</p>
      </div>
      <SectionRows flush>{children}</SectionRows>
    </div>
  );
}

interface PasskeyRowProps {
  passkeys: Passkey[];
  canAdd: boolean;
  onChange: () => void;
}

function PasskeyRow({ passkeys, canAdd, onChange }: PasskeyRowProps) {
  const { t } = useTranslation();
  const [isAddOpen, setIsAddOpen] = useState(false);
  const [isManaging, setIsManaging] = useState(false);

  return (
    <>
      <Row
        icon={Fingerprint}
        label={t("profile.passkeys.title")}
        description={passkeys.length > 0 ? t("profile.oauthAccounts.connected") : t("profile.oauthAccounts.notConnected")}
      >
        <Button
          variant="glass"
          size="sm"
          className={ROW_BUTTON_CLASS}
          onClick={() => (passkeys.length > 0 ? setIsManaging(true) : setIsAddOpen(true))}
        >
          {passkeys.length > 0 ? t("profile.passkeys.manage") : t("profile.oauthAccounts.connect")}
        </Button>
      </Row>

      {isAddOpen && (
        <Modal onClose={() => setIsAddOpen(false)} size="sm">
          <PasskeyAddDialogBody onAdded={onChange} />
        </Modal>
      )}

      {isManaging && (
        <Modal onClose={() => setIsManaging(false)} size="sm">
          <PasskeysManageDialogBody passkeys={passkeys} canAdd={canAdd} onChange={onChange} />
        </Modal>
      )}
    </>
  );
}

/** The name first, then the browser's own passkey prompt; the name may stay empty. */
function PasskeyAddDialogBody({ onAdded }: { onAdded: () => void }) {
  const { t } = useTranslation();
  const close = useModalClose();
  const [name, setName] = useState("");
  const [isAdding, setIsAdding] = useState(false);

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault();
    setIsAdding(true);
    try {
      const optionsJSON = await getPasskeyRegistrationOptions();
      const response = await startRegistration({ optionsJSON: optionsJSON as never });
      await verifyPasskeyRegistration(response as unknown as Record<string, unknown>, name.trim() || null);
      onAdded();
      close();
    } catch (err) {
      if (err instanceof Error && err.name === "NotAllowedError") {
        toast.error(t("profile.passkeys.cancelled"));
      } else if (err instanceof Error && err.name === "NotSupportedError") {
        toast.error(t("profile.passkeys.notSupported"));
      } else {
        toast.error(getErrorMessage(err, t("profile.passkeys.addError")));
      }
      setIsAdding(false);
    }
  };

  return (
    <>
      <DialogHeader icon={Fingerprint} title={t("profile.passkeys.addButton")} />

      <form onSubmit={(event) => void handleSubmit(event)} className="flex min-h-0 flex-1 flex-col">
        <div className="flex flex-col gap-3 p-4">
          <Field label={t("profile.passkeys.namePrompt")} htmlFor="passkey-add-name" hint={t("profile.passkeys.nameHint")}>
            <Input
              id="passkey-add-name"
              value={name}
              onChange={(event) => setName(event.target.value)}
              placeholder={t("profile.passkeys.namePlaceholder")}
              autoFocus
            />
          </Field>
        </div>
        <div className={`${GLASS_DIALOG_FOOTER_CLASS} shrink-0 justify-end`}>
          <Button variant="glass" type="button" onClick={close}>
            {t("common.cancel")}
          </Button>
          <Button variant="glassAccent" type="submit" isLoading={isAdding}>
            {isAdding ? t("profile.passkeys.adding") : t("common.add")}
          </Button>
        </div>
      </form>
    </>
  );
}

interface PasskeysManageDialogBodyProps {
  passkeys: Passkey[];
  canAdd: boolean;
  onChange: () => void;
}

function PasskeysManageDialogBody({ passkeys, canAdd, onChange }: PasskeysManageDialogBodyProps) {
  const { t, i18n } = useTranslation();

  // "delete:<id>" while that request is in flight
  const [pendingAction, setPendingAction] = useState<string | null>(null);
  const [isAddOpen, setIsAddOpen] = useState(false);
  const [renameTarget, setRenameTarget] = useState<Passkey | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<Passkey | null>(null);

  const handleRename = async (passkey: Passkey, name: string): Promise<boolean> => {
    if (name === passkey.name) return true;
    try {
      await renamePasskey(passkey.id, name);
      onChange();
      return true;
    } catch (err) {
      toast.error(getErrorMessage(err, t("profile.passkeys.renameError")));
      return false;
    }
  };

  const handleDelete = async (passkey: Passkey) => {
    setPendingAction(`delete:${passkey.id}`);
    try {
      await deletePasskey(passkey.id);
      onChange();
    } catch (err) {
      toast.error(getErrorMessage(err, t("profile.passkeys.deleteError")));
    } finally {
      setPendingAction(null);
    }
  };

  return (
    <>
      <DialogHeader icon={Fingerprint} title={t("profile.passkeys.title")} />

      <div className={GLASS_DIALOG_PAD_CLASS}>
        <DialogCard>
          {passkeys.length === 0 && <EmptyState text={t("profile.passkeys.empty")} />}
          <SectionRows flush>
          {passkeys.map((passkey) => (
            <Row
              key={passkey.id}
              icon={Fingerprint}
              label={<span className="min-w-0 truncate">{passkey.name}</span>}
              description={
                passkey.last_used_at
                  ? t("profile.passkeys.lastUsed", { date: formatDate(passkey.last_used_at, i18n.language) })
                  : t("profile.passkeys.neverUsed")
              }
            >
              <IconButton size="8" onClick={() => setRenameTarget(passkey)} disabled={pendingAction !== null}>
                <Pencil className="size-4" />
              </IconButton>
              <IconButton
                size="8"
                tone="danger"
                onClick={() => setDeleteTarget(passkey)}
                disabled={pendingAction !== null}
                isLoading={pendingAction === `delete:${passkey.id}`}
              >
                <Trash2 className="size-4" />
              </IconButton>
            </Row>
          ))}
          </SectionRows>
        </DialogCard>
      </div>

      {canAdd && (
        <div className={`${GLASS_DIALOG_FOOTER_CLASS} shrink-0 justify-end`}>
          <Button variant="glassAccent" onClick={() => setIsAddOpen(true)}>
            {t("profile.passkeys.addButton")}
          </Button>
        </div>
      )}

      {isAddOpen && (
        <Modal onClose={() => setIsAddOpen(false)} size="sm">
          <PasskeyAddDialogBody onAdded={onChange} />
        </Modal>
      )}
      {renameTarget && (
        <PasskeyRenameDialog
          name={renameTarget.name}
          onRename={(name) => handleRename(renameTarget, name)}
          onClose={() => setRenameTarget(null)}
        />
      )}
      {deleteTarget && (
        <ConfirmDialog
          title={t("profile.passkeys.deleteTitle")}
          message={t("profile.passkeys.deleteConfirm")}
          confirmLabel={t("common.delete")}
          cancelLabel={t("common.cancel")}
          danger
          onConfirm={() => {
            void handleDelete(deleteTarget);
            setDeleteTarget(null);
          }}
          onCancel={() => setDeleteTarget(null)}
        />
      )}
    </>
  );
}

interface PasskeyRenameDialogProps {
  name: string;
  /** resolves true once saved; false keeps the dialog open with the typed name */
  onRename: (name: string) => Promise<boolean>;
  onClose: () => void;
}

function PasskeyRenameDialog({ name, onRename, onClose }: PasskeyRenameDialogProps) {
  return (
    <Modal onClose={onClose} size="sm">
      <PasskeyRenameDialogBody name={name} onRename={onRename} />
    </Modal>
  );
}

function PasskeyRenameDialogBody({ name, onRename }: Omit<PasskeyRenameDialogProps, "onClose">) {
  const { t } = useTranslation();
  const close = useModalClose();
  const [value, setValue] = useState(name);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const trimmed = value.trim();

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault();
    if (!trimmed) return;
    setIsSubmitting(true);
    const saved = await onRename(trimmed);
    setIsSubmitting(false);
    if (saved) close();
  };

  return (
    <>
      <DialogHeader icon={Pencil} title={t("profile.passkeys.renameTitle")} />

      <form onSubmit={(event) => void handleSubmit(event)} className="flex min-h-0 flex-1 flex-col">
        <div className="flex flex-col gap-3 p-4">
          <Field label={t("profile.passkeys.namePrompt")} htmlFor="passkey-rename" required>
            <Input id="passkey-rename" value={value} onChange={(event) => setValue(event.target.value)} autoFocus />
          </Field>
        </div>
        <div className={`${GLASS_DIALOG_FOOTER_CLASS} shrink-0 justify-end`}>
          <Button variant="glass" type="button" onClick={close}>
            {t("common.cancel")}
          </Button>
          <Button variant="glassAccent" type="submit" isLoading={isSubmitting} disabled={!trimmed}>
            {t("common.save")}
          </Button>
        </div>
      </form>
    </>
  );
}
