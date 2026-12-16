import { CreditCard } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import {
  getBlacklistSettings,
  updateBlacklistSettings,
  type BlacklistSubscriptionAction,
} from "@entities/blacklist/api";
import { getErrorMessage } from "@shared/api/http";
import { allValues } from "@shared/lib/all-values";
import { toast } from "@shared/lib/toast";
import { useAsyncResource } from "@shared/lib/use-async-resource";
import { ConfirmDialog } from "@shared/ui/ConfirmDialog";
import { Row } from "@shared/ui/glass/Row";
import { SectionRows } from "@shared/ui/glass/Section";
import { PillTabs } from "@shared/ui/PillTabs";

const ACTIONS = allValues<BlacklistSubscriptionAction>()(["NONE", "DISABLE", "DELETE"]);

export function BlacklistSubscriptionsRow({ canUpdate }: { canUpdate: boolean }) {
  const { t } = useTranslation();
  const [state, , setSettings] = useAsyncResource(getBlacklistSettings);
  const [isSaving, setIsSaving] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);

  if (state.kind !== "ready") return null;

  const save = async (action: BlacklistSubscriptionAction) => {
    setIsSaving(true);
    try {
      setSettings(await updateBlacklistSettings(action));
      toast.success(t("common.saved"));
    } catch (err) {
      toast.error(getErrorMessage(err, t("blacklist.subscriptions.saveError")));
    } finally {
      setIsSaving(false);
    }
  };

  const handleSelect = (action: BlacklistSubscriptionAction) => {
    if (action === state.data.subscription_action) return;
    if (action === "DELETE") setConfirmDelete(true);
    else void save(action);
  };

  return (
    <SectionRows>
      <Row
        icon={CreditCard}
        stackOnPhone="always"
        label={t("blacklist.subscriptions.label")}
        description={t(`blacklist.subscriptions.hints.${state.data.subscription_action}`)}
      >
        {/* phone: under the text and the icon too (44px circle + 12px gap), the label column alone is too narrow for three */}
        <div className="max-md:-ml-14 max-md:w-[calc(100%+3.5rem)]">
          <PillTabs
            items={ACTIONS.map((action) => ({ key: action, label: t(`blacklist.subscriptions.${action}`) }))}
            activeKey={state.data.subscription_action}
            onSelect={handleSelect}
            disabled={!canUpdate || isSaving}
          />
        </div>
      </Row>

      {confirmDelete && (
        <ConfirmDialog
          title={t("blacklist.subscriptions.deleteConfirmTitle")}
          message={t("blacklist.subscriptions.deleteConfirm")}
          confirmLabel={t("blacklist.subscriptions.deleteConfirmButton")}
          cancelLabel={t("common.cancel")}
          danger
          onConfirm={() => {
            setConfirmDelete(false);
            void save("DELETE");
          }}
          onCancel={() => setConfirmDelete(false)}
        />
      )}
    </SectionRows>
  );
}
