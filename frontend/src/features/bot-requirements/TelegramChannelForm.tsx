import { Megaphone } from "lucide-react";
import { useEffect, useId, useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";
import { useLocation } from "react-router-dom";

import { getBotRequirements, updateTelegramChannel } from "@entities/settings/api";
import { usePermissions } from "@entities/user/use-current-user";
import { ApiError, getErrorMessage } from "@shared/api/http";
import { toast } from "@shared/lib/toast";
import { useAsyncResource } from "@shared/lib/use-async-resource";
import { useFieldValidation } from "@shared/lib/use-field-validation";
import { ErrorState } from "@shared/ui/glass/EmptyState";
import { Field } from "@shared/ui/glass/Field";
import { Input } from "@shared/ui/glass/Input";
import { Section, SectionFields } from "@shared/ui/glass/Section";
import { SaveFooter } from "@shared/ui/SaveFooter";
import { Spinner } from "@shared/ui/Spinner";

export const TELEGRAM_CHANNEL_SECTION_ID = "channel";

const CHANNEL_ID_PATTERN = /^-?\d+$/;

const blankToNull = (value: string): string | null => (value.trim() === "" ? null : value.trim());

// the channel button opens Telegram; the backend checks the same domains
const TELEGRAM_LINK_HOSTS: ReadonlySet<string> = new Set(["t.me", "telegram.me", "telegram.dog"]);

// "t.me/name" as copied from Telegram: the scheme is implied
function withScheme(value: string): string {
  const trimmed = value.trim();
  return trimmed === "" || trimmed.includes("://") ? trimmed : `https://${trimmed}`;
}

function isTelegramLink(value: string): boolean {
  try {
    const url = new URL(value);
    return (url.protocol === "https:" || url.protocol === "http:") && TELEGRAM_LINK_HOSTS.has(url.hostname.toLowerCase());
  } catch {
    return false;
  }
}

interface TelegramChannelFormProps {
  /** after a save: whether the channel has both the id and the link */
  onSaved: (ready: boolean) => void;
}

/** The shop's channel: the required subscription and broadcasts' channel posts both use it.
 *  Bot requirements underneath, saved on its own. */
export function TelegramChannelForm({ onSaved }: TelegramChannelFormProps) {
  const { t } = useTranslation();
  const canManage = usePermissions().includes("BOT_REQUIREMENTS_MANAGE");
  const [state, , setData] = useAsyncResource(getBotRequirements);
  const [channelId, setChannelId] = useState("");
  const [channelUrl, setChannelUrl] = useState("");
  const [isSubmitting, setIsSubmitting] = useState(false);
  const id = useId();
  const validation = useFieldValidation<"channelId" | "channelUrl">();

  // a link to #channel (the broadcast editor's) lands here once the card has its height
  const { hash } = useLocation();
  const isReady = state.kind === "ready";
  useEffect(() => {
    if (isReady && hash === `#${TELEGRAM_CHANNEL_SECTION_ID}`) {
      document.getElementById(TELEGRAM_CHANNEL_SECTION_ID)?.scrollIntoView({ behavior: "smooth", block: "start" });
    }
  }, [isReady, hash]);

  useEffect(() => {
    if (state.kind !== "ready") return;
    setChannelId(state.data.channel_id === null ? "" : String(state.data.channel_id));
    setChannelUrl(state.data.channel_url ?? "");
  }, [state]);

  const normalizedUrl = withScheme(channelUrl);
  const channelIdError =
    channelId.trim() !== "" && !CHANNEL_ID_PATTERN.test(channelId.trim()) ? t("settings.telegramChannel.idInvalid") : null;
  const channelUrlError =
    normalizedUrl !== "" && !isTelegramLink(normalizedUrl) ? t("settings.telegramChannel.urlInvalid") : null;
  const channelIdShown = validation.visible("channelId", channelIdError);
  const channelUrlShown = validation.visible("channelUrl", channelUrlError);

  const saved = state.kind === "ready" ? state.data : null;
  const dirty =
    saved !== null &&
    (channelId !== (saved.channel_id === null ? "" : String(saved.channel_id)) || channelUrl !== (saved.channel_url ?? ""));

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault();
    validation.submit();
    if (channelIdError !== null || channelUrlError !== null) return;
    setIsSubmitting(true);
    try {
      const settings = await updateTelegramChannel({
        channel_id: channelId.trim() === "" ? null : Number.parseInt(channelId, 10),
        channel_url: blankToNull(normalizedUrl),
      });
      setData(settings);
      onSaved(settings.channel_id !== null && settings.channel_url !== null);
      validation.reset();
      toast.success(t("common.saved"));
    } catch (err) {
      // the bot can't see the channel: said under the id, where it's fixed
      if (err instanceof ApiError && err.code === "CHANNEL_NOT_ACCESSIBLE") {
        validation.setServerError("channelId", getErrorMessage(err, t("common.errors.generic")));
      } else {
        toast.error(getErrorMessage(err, t("common.errors.generic")));
      }
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <form onSubmit={(event) => void handleSubmit(event)}>
      <Section
        id={TELEGRAM_CHANNEL_SECTION_ID}
        icon={Megaphone}
        title={t("settings.telegramChannel.title")}
        description={t("settings.telegramChannel.description")}
        footer={state.kind === "ready" && canManage && <SaveFooter dirty={dirty} saving={isSubmitting} />}
      >
        {state.kind === "loading" && <Spinner size="card" />}
        {state.kind === "error" && <ErrorState text={t("common.loadError")} />}
        {state.kind === "ready" && (
          <fieldset disabled={!canManage} className="contents">
            <SectionFields>
              <Field label={t("settings.telegramChannel.id")} htmlFor={`${id}-channel-id`} error={channelIdShown}>
                <Input
                  id={`${id}-channel-id`}
                  type="text"
                  inputMode="numeric"
                  value={channelId}
                  onChange={(event) => {
                    setChannelId(event.target.value);
                    validation.changed("channelId");
                  }}
                  onBlur={validation.touch("channelId")}
                  aria-invalid={channelIdShown !== undefined}
                />
              </Field>
              <Field label={t("settings.telegramChannel.url")} htmlFor={`${id}-channel-url`} error={channelUrlShown}>
                {/* text, not url: the browser would refuse "t.me/name" without a scheme */}
                <Input
                  id={`${id}-channel-url`}
                  type="text"
                  inputMode="url"
                  placeholder={t("settings.telegramChannel.urlPlaceholder")}
                  value={channelUrl}
                  onChange={(event) => setChannelUrl(event.target.value)}
                  onBlur={validation.touch("channelUrl")}
                  aria-invalid={channelUrlShown !== undefined}
                />
              </Field>
            </SectionFields>
          </fieldset>
        )}
      </Section>
    </form>
  );
}
