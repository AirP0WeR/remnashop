import { useTranslation } from "react-i18next";

import { ApiError, getErrorMessage } from "@shared/api/http";

/** A failed link; one refused because another account holds the method says how to move it. */
export function LinkError({ error }: { error: unknown }) {
  const { t } = useTranslation();
  if (error instanceof ApiError && error.code === "MERGE_ACCOUNT_PRIVILEGED") {
    return (
      <>
        <p className="text-sm text-error">{t("profile.oauthAccounts.taken")}</p>
        <p className="text-sm text-foreground/90">{t("profile.oauthAccounts.takenHint")}</p>
      </>
    );
  }
  return <p className="text-sm text-error">{getErrorMessage(error, t("common.errors.generic"))}</p>;
}
