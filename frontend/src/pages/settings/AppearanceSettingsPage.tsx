import { usePermissions } from "@entities/user/use-current-user";
import { AppearanceSettingsForm } from "@features/appearance-settings/AppearanceSettingsForm";
import { ThemeSettingsCard } from "@features/appearance-settings/ThemeSettingsCard";

export function AppearanceSettingsPage() {
  const permissions = usePermissions();
  return (
    <div className="flex flex-col gap-5">
      <AppearanceSettingsForm target="dashboard" />
      {permissions.includes("APPEARANCE_THEME_MANAGE") && <ThemeSettingsCard />}
      <AppearanceSettingsForm target="cabinet" />
    </div>
  );
}
