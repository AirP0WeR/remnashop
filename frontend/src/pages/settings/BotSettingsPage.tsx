import { useState } from "react";

import { usePermissions } from "@entities/user/use-current-user";
import { BotCommandsForm } from "@features/bot-commands/BotCommandsForm";
import { BotRequirementsForm } from "@features/bot-requirements/BotRequirementsForm";
import { TelegramChannelForm } from "@features/bot-requirements/TelegramChannelForm";
import { BotSettingsForm } from "@features/bot-settings/BotSettingsForm";
import { DialogCanvasEditor } from "@features/dialog-canvas-editor/DialogCanvasEditor";
import { EmojiPacksManager } from "@features/emoji-packs/EmojiPacksManager";

export function BotSettingsPage() {
  const permissions = usePermissions();
  const [channelReady, setChannelReady] = useState<boolean | null>(null);
  return (
    <div className="flex flex-col gap-5">
      {permissions.includes("BOT_SETTINGS_VIEW") && <BotSettingsForm />}
      {permissions.includes("BOT_REQUIREMENTS_VIEW") && (
        <>
          <TelegramChannelForm onSaved={setChannelReady} />
          <BotRequirementsForm channelReady={channelReady} />
        </>
      )}
      {permissions.includes("DIALOGS_CATALOG_VIEW") && permissions.includes("DIALOGS_WINDOWS_VIEW") && (
        <DialogCanvasEditor />
      )}
      {permissions.includes("EMOJI_PACKS_VIEW") && <EmojiPacksManager />}
      {permissions.includes("BOT_COMMANDS_VIEW") && <BotCommandsForm />}
    </div>
  );
}
