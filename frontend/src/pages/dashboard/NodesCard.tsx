import { Globe2 } from "lucide-react";
import { useState } from "react";
import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";

import type { NodeCard, NodesOverview } from "@entities/overview/api";
import { formatBytes } from "@shared/lib/format";
import { formatRelative } from "@shared/lib/relative-time";
import type { AsyncState } from "@shared/lib/use-async-resource";
import { Badge } from "@shared/ui/Badge";
import { CellText } from "@shared/ui/CellText";
import { GLASS_INNER_CARD_CLASS } from "@shared/ui/classes";
import { IconCircle } from "@shared/ui/glass/IconCircle";
import { Section } from "@shared/ui/glass/Section";
import { EmptyState, ErrorState } from "@shared/ui/glass/EmptyState";
import { Spinner } from "@shared/ui/Spinner";
import { CardSwitch } from "@shared/ui/CardSwitch";

type View = "nodes" | "countries";

function statusDot(node: NodeCard): string {
  if (node.is_disabled) return "bg-muted-foreground";
  return node.is_connected ? "bg-success" : "bg-error";
}

function countryName(code: string, language: string): string {
  try {
    return new Intl.DisplayNames([language], { type: "region" }).of(code.toUpperCase()) ?? code;
  } catch {
    // not an ISO region code
    return code;
  }
}

function Kv({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex items-center justify-between gap-2 text-sm">
      <span className="min-w-0 truncate text-muted-foreground">{label}</span>
      <b className="shrink-0 whitespace-nowrap font-semibold tabular-nums text-foreground">{value}</b>
    </div>
  );
}

// laid out like the system card's processes: a card on desktop, a row on a phone
function StatusItem({
  code,
  dot,
  title,
  badge,
  sub,
  rows,
}: {
  code: string;
  dot: string;
  title: string;
  /** the phone row's only: in a ~200px desktop card it would cut the name short, the dot and rows tell the state */
  badge: ReactNode;
  /** the phone row's second line */
  sub: string;
  /** the desktop card's label/value lines */
  rows: [string, string][];
}) {
  const icon = (
    <span className="relative shrink-0">
      <IconCircle glyph={<span className="font-mono text-xs font-semibold">{code.slice(0, 2).toUpperCase()}</span>} />
      <i className={`absolute -bottom-px -right-px size-2.5 rounded-full ${dot}`} />
    </span>
  );
  return (
    <>
      <div className={`${GLASS_INNER_CARD_CLASS} flex items-center gap-2.5 p-3 md:hidden`}>
        {icon}
        <CellText title={title} sub={sub} className="flex-1" />
        {badge}
      </div>
      <div className={`${GLASS_INNER_CARD_CLASS} flex flex-col gap-2 p-3.5 max-md:hidden`}>
        <div className="mb-1 flex items-center justify-between gap-2">
          <span className="flex min-w-0 items-center gap-2.5 text-sm font-semibold text-foreground">
            {icon}
            <span className="truncate">{title}</span>
          </span>
        </div>
        {rows.map(([label, value]) => (
          <Kv key={label} label={label} value={value} />
        ))}
      </div>
    </>
  );
}

function NodeItem({ node }: { node: NodeCard }) {
  const { t, i18n } = useTranslation();
  const none = t("common.none");
  const live = !node.is_disabled && node.is_connected;
  const online = live ? node.users_online.toLocaleString(i18n.language) : none;
  const traffic = node.traffic_used_bytes === null ? none : formatBytes(node.traffic_used_bytes, i18n.language);
  const offlineSince =
    !node.is_disabled && !node.is_connected && node.offline_since
      ? formatRelative(node.offline_since, i18n.language)
      : null;
  const status = node.is_disabled
    ? t("dashboard.nodes.disabled")
    : !node.is_connected
      ? t("dashboard.nodes.offline")
      : null;
  return (
    <StatusItem
      code={node.country_code}
      dot={statusDot(node)}
      title={node.name}
      badge={status && <Badge tone={node.is_disabled ? "neutral" : "error"}>{status}</Badge>}
      // the badge already says offline
      sub={`${offlineSince ?? t("dashboard.nodes.onlineShort", { n: online })} · ${traffic}`}
      rows={[
        offlineSince
          ? [t("dashboard.nodes.offlineFor"), offlineSince]
          : [t("dashboard.nodes.online"), online],
        [t("dashboard.nodes.traffic"), traffic],
      ]}
    />
  );
}

function CountryItem({ country }: { country: NodesOverview["countries"][number] }) {
  const { t, i18n } = useTranslation();
  const language = i18n.language;
  const connected = country.connected.toLocaleString(language);
  const nodes = country.nodes.toLocaleString(language);
  const online = country.users_online.toLocaleString(language);
  const down = country.connected === 0;
  return (
    <StatusItem
      code={country.country_code}
      dot={down ? "bg-error" : country.connected < country.nodes ? "bg-warning" : "bg-success"}
      title={countryName(country.country_code, language)}
      badge={down && <Badge tone="error">{t("dashboard.nodes.offline")}</Badge>}
      sub={`${t("dashboard.nodes.connected", { count: country.nodes, connected, nodes })} · ${t("dashboard.nodes.onlineShort", { n: online })}`}
      rows={[
        [t("dashboard.nodes.nodes"), t("dashboard.nodes.connectedShort", { connected, nodes })],
        [t("dashboard.nodes.online"), online],
      ]}
    />
  );
}

export function NodesCard({ state }: { state: AsyncState<NodesOverview | null> }) {
  const { t } = useTranslation();
  const [view, setView] = useState<View>("nodes");
  const data = state.kind === "ready" ? state.data : null;
  const rows = data?.available ? (view === "nodes" ? data.nodes : data.countries) : [];

  return (
    <Section
      stretched
      className="min-h-0 flex-1 overflow-hidden"
      icon={Globe2}
      title={t("dashboard.nodes.title")}
      description={t("dashboard.nodes.description")}
      aside={
        <CardSwitch
          value={view}
          onChange={setView}
          options={[
            { value: "nodes", label: t("dashboard.nodes.nodes") },
            { value: "countries", label: t("dashboard.nodes.countries") },
          ]}
        />
      }
    >
      {state.kind === "loading" && <Spinner size="card" />}
      {state.kind === "error" && <ErrorState text={t("common.loadError")} />}
      {data && !data.available && (
        <EmptyState text={t("dashboard.remnawaveUnavailable")} />
      )}
      {data?.available && rows.length === 0 && (
        <EmptyState text={t("dashboard.nodes.empty")} />
      )}
      {data?.available && rows.length > 0 && (
        <div className="-mb-4 -mr-4 min-h-0 flex-1 overflow-y-scroll overscroll-contain pb-4 pr-[calc(1rem-var(--scrollbar-size))] pt-2">
          <div className="flex flex-col gap-2 pt-2 md:grid md:grid-cols-[repeat(auto-fill,minmax(200px,1fr))] md:gap-3">
            {view === "nodes"
              ? data.nodes.map((node) => <NodeItem key={node.name} node={node} />)
              : data.countries.map((country) => <CountryItem key={country.country_code} country={country} />)}
          </div>
        </div>
      )}
    </Section>
  );
}
