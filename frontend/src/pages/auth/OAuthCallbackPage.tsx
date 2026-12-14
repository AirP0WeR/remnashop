import { useEffect, useRef } from "react";
import { useTranslation } from "react-i18next";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";

import { getErrorMessage } from "@shared/api/http";
import { oauthConnectCallback, oauthLoginCallback, type OAuthProvider } from "@entities/auth/oauth";
import { BrandMark } from "@entities/appearance/BrandMark";
import { useBrandName } from "@entities/appearance/use-appearance";
import { consumeOAuthFlow } from "@shared/lib/oauth-flow";
import { toast } from "@shared/lib/toast";
import { saveAccessToken } from "@shared/lib/token-storage";
import { useDocumentTitle } from "@shared/lib/use-document-title";
import { EYEBROW_TYPE_CLASS, MESSAGE_TITLE_CLASS } from "@shared/ui/classes";
import { LanguagePicker } from "@widgets/language-picker/LanguagePicker";

function isOAuthProvider(value: string | undefined): value is OAuthProvider {
  return value === "github" || value === "telegram" || value === "oidc";
}

export function OAuthCallbackPage() {
  const { t } = useTranslation();
  const { provider } = useParams<{ provider: string }>();
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();
  const ranRef = useRef(false);
  const brandName = useBrandName();

  useDocumentTitle(brandName, t("auth.loginPageTitle"));

  useEffect(() => {
    if (ranRef.current) return;
    ranRef.current = true;

    const code = searchParams.get("code");
    const state = searchParams.get("state");
    const flow = consumeOAuthFlow();

    if (!isOAuthProvider(provider) || !code || !state || !flow) {
      toast.error(t("auth.oauth.invalidCallback"));
      navigate("/", { replace: true });
      return;
    }

    const run = async () => {
      try {
        if (flow.purpose === "login") {
          const result = await oauthLoginCallback(provider, { code, state });
          saveAccessToken(result.access_token);
          navigate("/dashboard", { replace: true });
        } else {
          await oauthConnectCallback(provider, { code, state });
          navigate("/dashboard/profile", { replace: true });
        }
      } catch (err) {
        toast.error(getErrorMessage(err, t("common.errors.generic")));
        navigate("/", { replace: true });
      }
    };

    void run();
  }, [provider, searchParams, navigate, t]);

  return <OAuthCallbackScreen />;
}

/** The wait while the provider's answer is exchanged; also shown on /dashboard/debug. */
export function OAuthCallbackScreen() {
  const { t } = useTranslation();
  const brandName = useBrandName();

  return (
    // the shop's mark inside a spinning ring
    <div className="relative flex min-h-screen flex-col items-center justify-center gap-8 px-4 text-center">
      <div className="absolute right-4 top-[calc(1rem+env(safe-area-inset-top))]">
        <LanguagePicker />
      </div>

      <div className="relative flex size-44 items-center justify-center text-primary">
        <span className="absolute inset-0 animate-spin rounded-full border-2 border-white/10 border-t-primary drop-shadow-[0_0_16px_currentColor] [animation-duration:1.4s]" />
        <BrandMark className="size-20" />
      </div>
      <div className="flex flex-col items-center gap-3">
        <span className={`${EYEBROW_TYPE_CLASS} text-primary`}>{brandName}</span>
        <h1 className={MESSAGE_TITLE_CLASS}>{t("auth.oauth.completingSignIn")}</h1>
        <p className="max-w-md text-base text-muted-foreground">{t("auth.oauth.completingSignInHint")}</p>
      </div>
    </div>
  );
}
