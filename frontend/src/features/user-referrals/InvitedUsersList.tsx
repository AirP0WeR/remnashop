import { UserMinus } from "lucide-react";
import { useMemo, useState } from "react";
import { useTranslation } from "react-i18next";

import { userName } from "@entities/user/display";
import { usePermissions } from "@entities/user/use-current-user";
import { type InvitedUser, listInvitedUsers } from "@entities/referrals/api";
import { useCanOpenUsers } from "@features/open-user/openable-user";
import { useOpenEntity } from "@shared/lib/entity-dialogs";
import { PillTabs } from "@shared/ui/PillTabs";
import { DetachInvitedDialog } from "@features/user-referrals/DetachInvitedDialog";
import { formatRewardAmounts } from "@features/user-referrals/format";
import { usePaginatedList } from "@shared/lib/use-paginated-list";
import { useDebouncedValue } from "@shared/lib/use-debounced-value";
import { Badge } from "@shared/ui/Badge";
import { IconButton } from "@shared/ui/IconButton";
import { Tooltip } from "@shared/ui/Tooltip";
import { DialogCard } from "@shared/ui/glass/DialogCard";
import { EmptyState, ErrorState } from "@shared/ui/glass/EmptyState";
import { LoadMoreButton } from "@shared/ui/LoadMoreButton";
import { SearchField } from "@shared/ui/SearchField";
import { Spinner } from "@shared/ui/Spinner";
import { UserRow } from "@shared/ui/UserRow";
import { formatDate } from "@shared/lib/relative-time";

const PAGE_SIZE = 10;
const SEARCH_DEBOUNCE_MS = 200;
const LEVELS = [1, 2, 3];

export function InvitedUsersList({ userId }: { userId: number }) {
  const { t } = useTranslation();
  const [level, setLevel] = useState<number | undefined>(undefined);
  const [searchInput, setSearchInput] = useState("");
  const search = useDebouncedValue(searchInput, SEARCH_DEBOUNCE_MS);

  return (
    <div className="flex flex-col gap-2.5">
      {/* phone: the level tabs under the search, four don't fit beside it */}
      <div className="grid grid-cols-1 items-end gap-2 md:grid-cols-2">
        <SearchField
          id={`referral-invited-search-${userId}`}
          placeholder={t("referrals.dialog.searchPlaceholder")}
          value={searchInput}
          onChange={setSearchInput}
        />
        <div className="min-w-0">
          <PillTabs
            items={[
              { key: "ALL", label: t("referrals.dialog.levelAll") },
              ...LEVELS.map((value) => ({ key: String(value), label: String(value) })),
            ]}
            activeKey={level === undefined ? "ALL" : String(level)}
            onSelect={(key) => setLevel(key === "ALL" ? undefined : Number(key))}
          />
        </div>
      </div>
      {/* keyed by filters: a change remounts and refetches from page 1 */}
      <InvitedUsersPage key={`${level}-${search}`} userId={userId} level={level} search={search} />
    </div>
  );
}

/** One filtered list, newest first; on its own (no filters) in the user card's Invited tab. */
export function InvitedUsersPage({
  userId,
  level,
  search = "",
}: {
  userId: number;
  level?: number;
  search?: string;
}) {
  const { t, i18n } = useTranslation();
  const { openUser: openUserCard } = useOpenEntity();
  const canOpenUsers = useCanOpenUsers();
  const filters = useMemo(() => ({ level, search: search || undefined, pageSize: PAGE_SIZE }), [level, search]);
  const permissions = usePermissions();
  const canDetach =
    permissions.includes("REFERRALS_INVITED_DETACH") && permissions.includes("REFERRALS_INVITED_DETACH_PREVIEW");
  const [detaching, setDetaching] = useState<{ id: number; name: string } | null>(null);
  const { state, isLoadingMore, hasMore, loadMore, reload } = usePaginatedList(
    (current: typeof filters, page, signal) => listInvitedUsers(userId, { ...current, page }, signal),
    filters,
  );

  const openUser = (item: InvitedUser) => {
    if (!item.user) return;
    openUserCard(item.user.id);
  };

  const subtitle = (item: InvitedUser, rewards: string[]) => (
    <span className="flex min-w-0 gap-1">
      {item.via && (
        <>
          <span className="truncate">{t("referrals.dialog.via", { name: userName(item.via, t) })}</span>
          <span className="shrink-0">
            <span className="font-mono">#{item.via.id}</span> ·
          </span>
        </>
      )}
      <span className="shrink-0">{formatDate(item.created_at, i18n.language)}</span>
      {rewards.length > 0 && <span className="truncate md:hidden">· {rewards.join(" · ")}</span>}
    </span>
  );

  return (
    <>
      <DialogCard>
        {state.kind === "loading" && <Spinner size="card" />}
        {state.kind === "error" && <ErrorState text={t("common.loadError")} />}
        {state.kind === "ready" && state.items.length === 0 && (
          <EmptyState text={t("referrals.dialog.invitedEmpty")} />
        )}
        {state.kind === "ready" &&
          state.items.map((item, index) => {
            const rewards = formatRewardAmounts(t, item.reward_amounts);
            return (
              <UserRow
                key={item.user?.id ?? `deleted-${index}`}
                name={item.user && userName(item.user, t)}
                id={item.user?.id}
                unnamed={Boolean(item.user && !item.user.name)}
                subtitle={subtitle(item, rewards)}
                aside={
                  <>
                    <Badge tone={item.level === 1 ? "accent" : "neutral"}>
                      {t("referrals.list.levelBadge", { level: item.level })}
                    </Badge>
                    {/* phone: rewards move into the subtitle */}
                    <span className="flex w-24 shrink-0 flex-col items-end text-xs leading-tight tabular-nums max-md:hidden">
                      {rewards.length === 0 && <span className="text-muted-foreground">{t("common.none")}</span>}
                      {rewards.map((reward) => (
                        <span key={reward} className="max-w-full truncate font-semibold text-foreground">
                          {reward}
                        </span>
                      ))}
                    </span>
                    {canDetach &&
                      (item.user && item.level === 1 ? (
                        <IconButton
                          size="8"
                          tone="danger"
                          data-row-button
                          className="relative"
                          onClick={() => item.user && setDetaching({ id: item.user.id, name: userName(item.user, t) })}
                        >
                          <UserMinus className="size-4" />
                          <Tooltip text={t("referrals.detach.title")} side="top" />
                        </IconButton>
                      ) : (
                        // keeps the badge and reward columns in line with the detachable rows
                        <span data-row-button className="size-8 shrink-0" />
                      ))}
                  </>
                }
                onClick={canOpenUsers && item.user ? () => openUser(item) : undefined}
              />
            );
          })}
        {state.kind === "ready" && hasMore && (
          <div className="px-2.5 py-1">
            <LoadMoreButton
              onClick={() => void loadMore()}
              isLoading={isLoadingMore}
              shown={state.items.length}
              total={state.total}
            />
          </div>
        )}
      </DialogCard>
      {detaching && (
        <DetachInvitedDialog userId={userId} invitee={detaching} onDetached={reload} onClose={() => setDetaching(null)} />
      )}
    </>
  );
}
