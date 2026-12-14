import type { TFunction } from "i18next";
import { createPortal } from "react-dom";
import { ArrowUpCircle, Clock, ExternalLink, GitBranch, GitCommit, Globe, Info, Server, Star } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import { useEffect, useRef, useState, type ComponentType, type ReactNode } from "react";
import { useTranslation } from "react-i18next";

import { formatDateTime } from "@shared/lib/relative-time";
import { getSystemMetadata, type SystemMetadata } from "@shared/api/system";
import { toggleDebugBar, useDebugState } from "@shared/lib/debug-bar";
import { githubApiUrl, isHttpsUrl, TELEGRAM_URL } from "@shared/lib/external-links";
import { isNewerVersion } from "@shared/lib/version-compare";
import { GithubIcon, TelegramIcon } from "@shared/ui/BrandIcons";
import { InfoRow } from "@shared/ui/InfoRow";
import { DialogHeader } from "@shared/ui/glass/DialogHeader";
import { IconCircle } from "@shared/ui/glass/IconCircle";
import { ModalCloseContext, useDialogFocus } from "@shared/ui/modal-hooks";
import { Tag } from "@shared/ui/Tag";
import { LABEL_CLASSNAME, MOBILE_NAV_ROW_CLASSNAME, SIDEBAR_PILL_CLASSNAME } from "@widgets/sidebar/nav-pill";
import { GLASS_DIALOG_CLASS, GLASS_DIALOG_FOOTER_CLASS, GLASS_DIALOG_PAD_CLASS, GLASS_LINK_BUTTON_CLASS, GLASS_PLATE_CLASS, OVERLAY_PADDING_CLASS } from "@shared/ui/classes";
import { Pressable } from "@shared/ui/Pressable";

interface GithubRelease {
  tag_name: string;
  html_url: string;
}

interface GithubCompare {
  ahead_by: number;
  html_url: string;
}

type GitInfo = SystemMetadata["git"];

interface UpdateCheck {
  latest?: GithubRelease;
  compare?: GithubCompare;
}

interface Update {
  badge: string;
  label: string;
  url: string;
}

const DEV_BRANCH = "dev";

const LONG_PRESS_MS = 600;
// the debug bar's preview of a CI image; local builds carry no git data
const FAKE_OFFICIAL_GIT = {
  commit_sha: "4409409c5a7e1f3b8d2c6e0a9f4b7d1c3e5a8f20",
  commit_date: "2026-11-03T09:30:00Z",
  branch: "main",
  is_official_build: true,
};

export function BuildInfoBadge({ mobile = false }: { mobile?: boolean }) {
  const labelClass = mobile ? "truncate" : LABEL_CLASSNAME;
  const renderOverlay = (content: ReactNode) => mobile ? createPortal(content, document.body) : content;
  const { t } = useTranslation();
  const { fakeUpdate, fakeOfficialBuild } = useDebugState();
  const [metadata, setMetadata] = useState<SystemMetadata | null>(null);
  const [stars, setStars] = useState<number | null>(null);
  const [isOpen, setIsOpen] = useState(false);
  const longPressTimer = useRef<number | null>(null);
  const didLongPress = useRef(false);

  useEffect(() => {
    const controller = new AbortController();

    getSystemMetadata(controller.signal)
      .then((data) => {
        if (controller.signal.aborted) return;
        setMetadata(data);

        fetch(githubApiUrl(data.repository_url), { signal: controller.signal })
          .then((response) => (response.ok ? (response.json() as Promise<{ stargazers_count: number }>) : null))
          .then((repo) => {
            if (!controller.signal.aborted && repo) setStars(repo.stargazers_count);
          })
          .catch(() => {});
      })
      .catch(() => {});

    return () => controller.abort();
  }, []);

  // only a CI build can be compared against releases
  const shopUpdate = useAvailableUpdate(
    metadata?.git.is_official_build ? metadata.repository_url : null,
    metadata?.git.branch ?? null,
    metadata?.git.commit_sha ?? null,
  );
  // the cabinet reports its build only from a CI image
  const cabinet = metadata?.cabinet ?? null;
  const cabinetUpdate = useAvailableUpdate(
    cabinet?.version ? cabinet.repository_url : null,
    cabinet?.git.branch ?? null,
    cabinet?.git.commit_sha ?? null,
  );


  const startLongPress = () => {
    didLongPress.current = false;
    longPressTimer.current = window.setTimeout(() => {
      didLongPress.current = true;
      toggleDebugBar();
    }, LONG_PRESS_MS);
  };

  const cancelLongPress = () => {
    if (longPressTimer.current !== null) clearTimeout(longPressTimer.current);
    longPressTimer.current = null;
  };

  const handleOpen = () => {
    cancelLongPress();
    // Keyboard activation never fires pointerdown, so clear the flag here too.
    if (didLongPress.current) {
      didLongPress.current = false;
      return;
    }
    setIsOpen(true);
  };

  if (!metadata) return null;

  const git = fakeOfficialBuild ? FAKE_OFFICIAL_GIT : metadata.git;
  const currentVersion = metadata.version;
  const update = toUpdate(
    fakeUpdate ? { latest: { tag_name: "v999.0.0", html_url: `${metadata.repository_url}/releases` } } : shopUpdate,
    currentVersion,
    t,
  );
  const cabinetVersionUpdate = cabinet?.version ? toUpdate(cabinetUpdate, cabinet.version, t) : null;

  return (
    <>
      <Pressable
        type="button"
        onClick={handleOpen}
        onPointerDown={mobile ? undefined : startLongPress}
        onPointerUp={cancelLongPress}
        onPointerLeave={cancelLongPress}
        onContextMenu={(event) => event.preventDefault()}
        className={mobile ? MOBILE_NAV_ROW_CLASSNAME : SIDEBAR_PILL_CLASSNAME}
      >
        <span className="relative flex shrink-0">
          <Info className="size-4" />
          {/* the cabinet's update: its version is only in the dialog */}
          {cabinetVersionUpdate && (
            <span className="absolute -right-0.5 -top-0.5 size-2 rounded-full bg-primary shadow-[0_0_6px_var(--color-primary)]" />
          )}
        </span>
        <span className={`${labelClass} font-mono`}>{currentVersion}</span>
        {update && (
          <span
            className={`${labelClass} ml-auto rounded-full border border-primary/40 bg-accent px-2 py-1 font-mono text-[11px] font-semibold leading-none text-primary shadow-[0_0_10px_color-mix(in_srgb,var(--color-primary)_40%,transparent)]`}
          >
            {update.badge}
          </span>
        )}
      </Pressable>

      {renderOverlay(<AnimatePresence>
        {isOpen && (
          <motion.div
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            transition={{ duration: 0.15, ease: "easeOut" }}
            className={`fixed inset-0 ${mobile ? "z-60" : "z-40"} flex items-center justify-center bg-black/55 backdrop-blur-3xl ${OVERLAY_PADDING_CLASS}`}
          >
            <button
              type="button"
              tabIndex={-1}
              className="absolute inset-0 cursor-default"
              onClick={() => setIsOpen(false)}
            />

            <BuildInfoPanel onEscape={() => setIsOpen(false)}>
            <DialogHeader icon={Info} title={t("buildInfo.title")} />

            <div className={`flex flex-col gap-3 ${GLASS_DIALOG_PAD_CLASS}`}>
              <ProductCard
                icon={Server}
                name={t("buildInfo.shop")}
                version={`v${currentVersion}`}
                update={update}
                git={git}
                repositoryUrl={metadata.repository_url}
              />

              {cabinet && (
                <ProductCard
                  icon={Globe}
                  name={t("buildInfo.cabinet")}
                  version={cabinet.version ? `v${cabinet.version}` : t("buildInfo.cabinetVersionUnknown")}
                  update={cabinetVersionUpdate}
                  git={cabinet.git}
                  repositoryUrl={cabinet.repository_url}
                />
              )}
            </div>

            <div className={GLASS_DIALOG_FOOTER_CLASS}>
              <Pressable as="a" href={TELEGRAM_URL} target="_blank" rel="noreferrer" className={GLASS_LINK_BUTTON_CLASS}>
                <TelegramIcon className="size-4" />
                {t("buildInfo.telegramButton")}
              </Pressable>
              <Pressable as="a" href={metadata.repository_url} target="_blank" rel="noreferrer" className={GLASS_LINK_BUTTON_CLASS}>
                <GithubIcon className="size-4" />
                {t("buildInfo.githubButton")}
                {stars !== null && (
                  <Tag>
                    <Star className="size-2.5" />
                    {stars}
                  </Tag>
                )}
              </Pressable>
            </div>
            </BuildInfoPanel>
          </motion.div>
        )}
      </AnimatePresence>)}
    </>
  );
}

// Own overlay and animation on purpose (not Modal), but the same keyboard and a11y behaviour as one:
// mounted only while open, so useDialogFocus runs on open and restores focus on close.
function BuildInfoPanel({ onEscape, children }: { onEscape: () => void; children: ReactNode }) {
  const panelRef = useRef<HTMLDivElement>(null);
  useDialogFocus(panelRef, onEscape);

  return (
    <motion.div
      ref={panelRef}
      data-dialog
      tabIndex={-1}
      initial={{ opacity: 0, scale: 0.94, y: 8 }}
      animate={{ opacity: 1, scale: 1, y: 0 }}
      exit={{ opacity: 0, scale: 0.94, y: 8 }}
      transition={{ duration: 0.18, ease: "easeOut" }}
      className={`relative z-50 w-full max-w-sm outline-none ${GLASS_DIALOG_CLASS}`}
    >
      <ModalCloseContext.Provider value={onEscape}>{children}</ModalCloseContext.Provider>
    </motion.div>
  );
}

interface ProductCardProps {
  icon: ComponentType<{ className?: string }>;
  name: string;
  version: string;
  update: Update | null;
  git: GitInfo;
  repositoryUrl: string;
}

function ProductCard({ icon, name, version, update, git, repositoryUrl }: ProductCardProps) {
  return (
    <div className={`${GLASS_PLATE_CLASS} flex flex-col`}>
      <div className="flex items-center justify-between gap-3 p-3">
        <div className="flex min-w-0 items-center gap-3">
          <IconCircle icon={icon} />
          <div className="min-w-0">
            <div className="text-sm font-semibold text-foreground">{name}</div>
            <div className="font-mono text-xs text-muted-foreground">{version}</div>
          </div>
        </div>

        {update && isHttpsUrl(update.url) && (
          <Pressable
            as="a"
            href={update.url}
            target="_blank"
            rel="noreferrer"
            className="flex h-8 shrink-0 items-center gap-1.5 rounded-full border border-primary/35 bg-primary/15 px-3 font-mono text-xs font-medium text-primary transition-colors hover:bg-primary/20"
          >
            <ArrowUpCircle className="size-3.5" />
            {update.label}
          </Pressable>
        )}
      </div>

      <GitInfoRows git={git} repositoryUrl={repositoryUrl} />
    </div>
  );
}

function useAvailableUpdate(repositoryUrl: string | null, branch: string | null, commitSha: string | null): UpdateCheck | null {
  const [check, setCheck] = useState<UpdateCheck | null>(null);

  useEffect(() => {
    if (!repositoryUrl) return;
    const controller = new AbortController();
    // a dev build has no release to compare with, so count the commits it misses instead
    const compareSha = branch === DEV_BRANCH ? commitSha : null;
    const url = compareSha
      ? githubApiUrl(repositoryUrl, `/compare/${compareSha}...${DEV_BRANCH}`)
      : githubApiUrl(repositoryUrl, "/releases/latest");

    fetch(url, { signal: controller.signal })
      .then((response) => (response.ok ? (response.json() as Promise<GithubCompare & GithubRelease>) : null))
      .then((body) => {
        if (controller.signal.aborted || !body) return;
        setCheck(compareSha ? { compare: body } : { latest: body });
      })
      .catch(() => {});

    return () => controller.abort();
  }, [repositoryUrl, branch, commitSha]);

  return check;
}

function toUpdate(check: UpdateCheck | null, currentVersion: string, t: TFunction): Update | null {
  if (check?.compare && check.compare.ahead_by > 0) {
    const count = check.compare.ahead_by;
    return { badge: `+${count}`, label: t("buildInfo.newCommits", { count }), url: check.compare.html_url };
  }
  if (check?.latest && isNewerVersion(check.latest.tag_name, currentVersion)) {
    return { badge: check.latest.tag_name, label: check.latest.tag_name, url: check.latest.html_url };
  }
  return null;
}

function GitInfoRows({ git, repositoryUrl }: { git: GitInfo; repositoryUrl: string }) {
  const { t, i18n } = useTranslation();
  if (!git.is_official_build || !(git.branch || git.commit_sha)) return null;

  return (
    <div className="flex flex-col border-t border-white/[0.08] px-1 py-1.5">
      {git.branch && (
        <InfoRow icon={GitBranch} label={t("buildInfo.branch")} copyValue={git.branch} mono>
          {git.branch}
        </InfoRow>
      )}

      {git.commit_sha && (
        <InfoRow
          icon={GitCommit}
          label={t("buildInfo.commit")}
          copyValue={git.commit_sha}
          action={
            <Pressable
              as="a"
              href={`${repositoryUrl}/commit/${git.commit_sha}`}
              target="_blank"
              rel="noreferrer"
              // -m-1 p-1: a round 22px press area, the row's layout unchanged
              className="-m-1 rounded-full p-1 text-muted-foreground transition-colors hover:text-primary"
            >
              <ExternalLink className="size-3.5" />
            </Pressable>
          }
          mono
        >
          {git.commit_sha.slice(0, 7)}
        </InfoRow>
      )}

      {git.commit_sha && git.commit_date && (
        <InfoRow
          icon={Clock}
          label={t("buildInfo.commitDate")}
          copyValue={formatDateTime(git.commit_date, i18n.language)}
          mono
        >
          {formatDateTime(git.commit_date, i18n.language)}
        </InfoRow>
      )}
    </div>
  );
}
