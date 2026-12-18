import { AppearanceSettingsForm } from "@features/appearance-settings/AppearanceSettingsForm";
import { useWithoutSavedCustomCss } from "@entities/appearance/use-appearance";

export function AppearanceSettingsPage() {
  useWithoutSavedCustomCss();
  return (
    <div className="flex flex-col gap-5">
      <AppearanceSettingsForm target="dashboard" />
      <AppearanceSettingsForm target="cabinet" />
    </div>
  );
}
