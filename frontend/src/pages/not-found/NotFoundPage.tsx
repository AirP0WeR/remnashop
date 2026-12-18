import { ArrowLeft, Compass, Home } from "lucide-react";
import { useTranslation } from "react-i18next";
import { useNavigate } from "react-router-dom";

import { useBrandName } from "@entities/appearance/use-appearance";
import { CurrentUserProvider } from "@entities/user/CurrentUserProvider";
import { useCurrentUser } from "@entities/user/use-current-user";
import { getAccessToken } from "@shared/lib/token-storage";
import { useDocumentTitle } from "@shared/lib/use-document-title";
import { Button } from "@shared/ui/Button";
import { EYEBROW_CLASS, GLASS_PLATE_CLASS, GLASS_SOLID_LINK_BUTTON_CLASS } from "@shared/ui/classes";
import { Pressable } from "@shared/ui/Pressable";
import { FullScreenMessage } from "@widgets/full-screen-message/FullScreenMessage";
import { isNavItemVisible, NAV_ITEMS } from "@widgets/sidebar/nav-items";

const SECTION_LINK_LIMIT = 6;

export function NotFoundPage() {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const brandName = useBrandName();
  useDocumentTitle(brandName, t("errors.notFoundTitle"));

  return (
    <FullScreenMessage
      icon={Compass}
      tone="primary"
      code="404"
      eyebrow={t("errors.notFoundEyebrow")}
      title={t("errors.notFoundTitle")}
      description={t("errors.notFoundDescription")}
      actions={
        <>
          {window.history.length > 1 && (
            <Button variant="glass" icon={ArrowLeft} onClick={() => navigate(-1)}>
              {t("errors.back")}
            </Button>
          )}
          <Pressable as="link" to="/" className={`${GLASS_SOLID_LINK_BUTTON_CLASS} px-3.5`}>
            <Home className="size-4" />
            {t("errors.notFoundButton")}
          </Pressable>
        </>
      }
    >
      {/* signed out, the links would only bounce to the sign-in page */}
      {getAccessToken() && (
        <CurrentUserProvider>
          <SectionLinks />
        </CurrentUserProvider>
      )}
    </FullScreenMessage>
  );
}

// the sidebar's first sections this account may open
function SectionLinks() {
  const { t } = useTranslation();
  const user = useCurrentUser();
  if (user.kind !== "ready") return null;

  const items = NAV_ITEMS.filter((item) => isNavItemVisible(item, user.data.effective_permissions)).slice(
    0,
    SECTION_LINK_LIMIT,
  );

  return (
    <div className="mt-2 flex w-full flex-col gap-2">
      <span className={EYEBROW_CLASS}>{t("errors.notFoundSections")}</span>
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">
        {items.map((item) => (
          <Pressable
            key={item.key}
            as="link"
            to={item.to}
            className={`${GLASS_PLATE_CLASS} flex items-center gap-2 px-3 py-2.5 text-sm text-foreground/90 transition-colors hover:bg-tint/[0.06]`}
          >
            <item.icon className="size-4 shrink-0 text-muted-foreground" />
            <span className="truncate">{t(`sidebar.${item.key}`)}</span>
          </Pressable>
        ))}
      </div>
    </div>
  );
}
