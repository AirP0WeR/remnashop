import { useTranslation } from "react-i18next";

import { usePermissions } from "@entities/user/use-current-user";
import { ApiError, getErrorMessage } from "@shared/api/http";
import type { Permission } from "@shared/types/rbac";

// merging another account into one's own; an admin has none of these by default
const MERGE_OWN_ACCOUNT: Permission[] = ["ADMINS_MANAGE", "STAFF_SELF_MANAGE", "USERS_MERGE", "USERS_MERGE_PREVIEW"];

/** A failed link; one refused because another account holds the method says how to move it. */
export function LinkError({ error }: { error: unknown }) {
  const { t } = useTranslation();
  const permissions = usePermissions();
  const canMerge = MERGE_OWN_ACCOUNT.every((permission) => permissions.includes(permission));
  if (error instanceof ApiError && error.code === "MERGE_ACCOUNT_PRIVILEGED") {
    return (
      <>
        <p className="text-sm text-error">{t("profile.oauthAccounts.taken")}</p>
        <p className="text-sm text-foreground/90">{canMerge ? t("profile.oauthAccounts.takenHint") : t("profile.oauthAccounts.takenAskOwner")}</p>
      </>
    );
  }
  return <p className="text-sm text-error">{getErrorMessage(error, t("common.errors.generic"))}</p>;
}
