import { ArrowLeft, LifeBuoy, Send } from "lucide-react";
import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import { closeTicket, getConversation, getTickets, PAGE_SIZE, replyToTicket } from "@entities/support/api";
import { usePermissions } from "@entities/user/use-current-user";
import { getErrorMessage } from "@shared/api/http";
import type { ApiSchema } from "@shared/api/schemas";
import { formatDateTime } from "@shared/lib/relative-time";
import { toast } from "@shared/lib/toast";
import { useAsyncResource } from "@shared/lib/use-async-resource";
import { Badge } from "@shared/ui/Badge";
import { Button } from "@shared/ui/Button";
import { ConfirmDialog } from "@shared/ui/ConfirmDialog";
import { EmptyState, ErrorState } from "@shared/ui/glass/EmptyState";
import { TextArea } from "@shared/ui/glass/Input";
import { Section, SectionFields } from "@shared/ui/glass/Section";
import { ListRow } from "@shared/ui/ListRow";
import { Spinner } from "@shared/ui/Spinner";

function useRefresh(reload: () => void) {
  useEffect(() => {
    const timer = window.setInterval(() => {
      if (!document.hidden) reload();
    }, 20000);
    return () => window.clearInterval(timer);
  }, [reload]);
}

function Status({ ticket }: { ticket: ApiSchema<"SupportTicketResponse"> }) {
  const { t } = useTranslation();
  if (ticket.closed) return <Badge>{t("tickets.closed")}</Badge>;
  if (ticket.answered) return <Badge tone="success">{t("tickets.answered")}</Badge>;
  return <Badge tone="warning">{t("tickets.waiting")}</Badge>;
}

function Pager({ page, total, change, messages = false }: {
  page: number;
  total: number;
  change: (page: number) => void;
  messages?: boolean;
}) {
  const { t } = useTranslation();
  if (page === 1 && total <= PAGE_SIZE) return null;
  return (
    <div className="flex flex-wrap justify-between gap-2">
      <Button variant="glass" disabled={page === 1} onClick={() => change(page - 1)}>
        {messages ? t("tickets.newer") : t("tickets.previous")}
      </Button>
      <Button variant="glass" disabled={page * PAGE_SIZE >= total} onClick={() => change(page + 1)}>
        {messages ? t("tickets.older") : t("tickets.next")}
      </Button>
    </div>
  );
}

export function SupportPage() {
  const { t } = useTranslation();
  const permissions = usePermissions();
  const [id, setId] = useState<number | null>(null);
  const [page, setPage] = useState(1);
  if (!permissions.includes("SUPPORT_TICKETS_VIEW")) return <ErrorState text={t("tickets.denied")} />;
  if (id !== null && permissions.includes("SUPPORT_TICKETS_DETAIL_VIEW")) {
    return <Conversation id={id} back={() => setId(null)} />;
  }
  return <Queue page={page} change={setPage} open={setId} />;
}

function Queue({ page, change, open }: { page: number; change: (page: number) => void; open: (id: number) => void }) {
  const { t, i18n } = useTranslation();
  const canRead = usePermissions().includes("SUPPORT_TICKETS_DETAIL_VIEW");
  const [state, reload] = useAsyncResource((signal) => getTickets(page, signal), { deps: [page] });
  useRefresh(reload);
  return (
    <Section icon={LifeBuoy} title={t("tickets.title")}>
      {state.kind === "loading" && <Spinner size="card" />}
      {state.kind === "error" && <ErrorState text={t("common.loadError")} />}
      {state.kind === "ready" && (
        <SectionFields>
          {!state.data.items.length && <EmptyState text={t("tickets.empty")} />}
          {state.data.items.map((ticket) => (
            <ListRow
              key={ticket.id}
              disabled={!canRead}
              onClick={() => open(ticket.id)}
              className="grid grid-cols-[minmax(0,1fr)_auto] items-center gap-2"
            >
              <span className="min-w-0">
                <span className="block truncate font-medium">#{ticket.id} · {ticket.subject}</span>
                <span className="block truncate text-xs text-muted-foreground">
                  {t("tickets.customer", { id: ticket.user_id })} · {formatDateTime(ticket.updated_at, i18n.language)}
                </span>
              </span>
              <Status ticket={ticket} />
            </ListRow>
          ))}
          <Pager page={page} total={state.data.total} change={change} />
        </SectionFields>
      )}
    </Section>
  );
}

function Conversation({ id, back }: { id: number; back: () => void }) {
  const { t, i18n } = useTranslation();
  const permissions = usePermissions();
  const [page, setPage] = useState(1);
  const [body, setBody] = useState("");
  const [confirm, setConfirm] = useState(false);
  const [busy, setBusy] = useState(false);
  const [state, reload] = useAsyncResource((signal) => getConversation(id, page, signal), { deps: [id, page] });
  useRefresh(reload);
  const data = state.kind === "ready" ? state.data : null;

  async function submit(close: boolean) {
    setConfirm(false);
    setBusy(true);
    try {
      if (close) await closeTicket(id);
      else await replyToTicket(id, body.trim());
      setBody("");
      setPage(1);
    } catch (err) {
      toast.error(getErrorMessage(err, t("common.errors.generic")));
    } finally {
      setBusy(false);
      reload();
    }
  }

  return (
    <Section
      icon={LifeBuoy}
      title={<span className="break-all">#{id} · {data?.ticket.subject}</span>}
      aside={<Button variant="secondary" icon={ArrowLeft} disabled={busy} onClick={back}>{t("errors.back")}</Button>}
    >
      {state.kind === "loading" && <Spinner size="card" />}
      {state.kind === "error" && <ErrorState text={t("common.loadError")} />}
      {data && (
        <SectionFields>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <Status ticket={data.ticket} />
            {!data.ticket.closed && permissions.includes("SUPPORT_TICKETS_CLOSE") && (
              <Button variant="glassDanger" disabled={busy} onClick={() => setConfirm(true)}>{t("tickets.close")}</Button>
            )}
          </div>
          <Pager page={page} total={data.total} change={setPage} messages />
          {data.items.map((message) => (
            <div key={message.id} className={message.staff ? "ml-6 rounded-2xl bg-primary/10 p-3" : "mr-6 rounded-2xl bg-tint/[0.04] p-3"}>
              <p className="text-xs text-muted-foreground">
                {message.staff ? t("tickets.staff") : t("tickets.customer", { id: data.ticket.user_id })}
                {" · "}{formatDateTime(message.created_at, i18n.language)}
              </p>
              <p className="mt-1 text-sm whitespace-pre-wrap [overflow-wrap:anywhere]">{message.body}</p>
            </div>
          ))}
          {!data.ticket.closed && page === 1 && permissions.includes("SUPPORT_TICKETS_REPLY") && (
            <>
              <TextArea rows={3} maxLength={3000} placeholder={t("tickets.placeholder")} value={body}
                disabled={busy} onChange={(event) => setBody(event.target.value)} />
              <Button variant="glassAccent" icon={Send} disabled={busy || !body.trim()} onClick={() => void submit(false)}>
                {t("tickets.reply")}
              </Button>
            </>
          )}
          {confirm && !data.ticket.closed && (
            <ConfirmDialog title={t("tickets.close")} message={t("tickets.confirm")} danger
              confirmLabel={t("tickets.close")} cancelLabel={t("common.cancel")}
              onCancel={() => setConfirm(false)} onConfirm={() => void submit(true)} />
          )}
        </SectionFields>
      )}
    </Section>
  );
}
