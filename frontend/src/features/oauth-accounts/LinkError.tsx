import { useTranslation } from "react-i18next";

import { usePermissions } from "@entities/user/use-current-user";
import { ApiError, getErrorMessage } from "@shared/api/http";
import type { Permission } from "@shared/types/rbac";

// merging another account into one's own; an admin has none of these by default
const MERGE_OWN_ACCOUNT: Permission[] = ["ADMINS_MANAGE", "STAFF_SELF_MANAGE", "USERS_MERGE", "USERS_MERGE_PREVIEW"];

/** Refused because another account holds the Telegram or the email; says how to move it. */
export function isTakenError(error: unknown): boolean {
  return error instanceof ApiError && error.code === "MERGE_ACCOUNT_PRIVILEGED";
}

/** A failed link, as the dialog's message. */
export function LinkError({ error, kind }: { error: unknown; kind: "telegram" | "email" }) {
  const { t } = useTranslation();
  const permissions = usePermissions();
  const canMerge = MERGE_OWN_ACCOUNT.every((permission) => permissions.includes(permission));
  if (isTakenError(error)) {
    return (
      <>
        <p className="text-sm leading-relaxed text-error">
          {kind === "telegram" ? t("profile.oauthAccounts.takenTelegram") : t("profile.oauthAccounts.takenEmail")}
        </p>
        <p className="text-sm leading-relaxed text-foreground/80">{canMerge ? t("profile.oauthAccounts.takenHint") : t("profile.oauthAccounts.takenAskOwner")}</p>
      </>
    );
  }
  return <p className="text-sm leading-relaxed text-error">{getErrorMessage(error, t("common.errors.generic"))}</p>;
}
