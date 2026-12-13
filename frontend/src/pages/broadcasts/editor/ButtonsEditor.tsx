import {
  FileText,
  Layers,
  Link,
  Menu,
  MessageSquareX,
  MousePointerClick,
  Plus,
  RefreshCw,
  Share2,
  ShoppingCart,
  Smartphone,
  PanelsTopLeft,
  Ticket,
  TicketPercent,
  Users,
  X,
} from "lucide-react";
import type { ComponentType } from "react";
import { useTranslation } from "react-i18next";

import type { BroadcastButtonKind } from "@entities/broadcasts/api";
import { EmojiPicker } from "@entities/emoji-packs/EmojiPicker";
import type { PickedEmoji } from "@entities/emoji-packs/EmojiPicker";
import type { Promocode } from "@entities/promocodes/api";
import { EmojiThumbnail } from "@features/dialog-canvas-editor/EmojiThumbnail";
import { ActionMenu } from "@shared/ui/ActionMenu";
import { EmptyState } from "@shared/ui/glass/EmptyState";
import { Field } from "@shared/ui/glass/Field";
import { Input } from "@shared/ui/glass/Input";
import { IconCircle } from "@shared/ui/glass/IconCircle";
import { Section, SectionRows } from "@shared/ui/glass/Section";
import { IconButton } from "@shared/ui/IconButton";
import { SelectDropdown } from "@shared/ui/SelectDropdown";

import {
  addButton,
  removeButton,
  setButtonIcon,
  setButtonKind,
  setButtonLabel,
  setButtonUrl,
} from "@pages/broadcasts/editor/form";
import type { EditorForm } from "@pages/broadcasts/editor/form";
import { allValues } from "@shared/lib/all-values";

const MAX_BUTTONS = 10;
// phone: kind | label, then target | remove
const ROW_GRID_CLASSNAME =
  "grid grid-cols-[32px_minmax(0,1fr)_minmax(0,1fr)_32px] items-center gap-3 sm:grid-cols-[32px_80px_minmax(0,1fr)_minmax(0,1.3fr)_32px]";

const PROMOCODE_VARIABLE_RE = /\{\s*\$promocode\s*\}/;
const REFERRAL_LINK_VARIABLE_RE = /\{\s*\$referral_link\s*\}/;

const KIND_ICON: Record<BroadcastButtonKind, ComponentType<{ className?: string }>> = {
  URL: Link,
  PROMOCODE: Ticket,
  MENU: Menu,
  CLOSE: MessageSquareX,
  SHARE_REFERRAL: Share2,
  BUY: ShoppingCart,
  SUBSCRIPTIONS: Layers,
  DEVICES: Smartphone,
  RENEW: RefreshCw,
  REFERRALS: Users,
  ENTER_PROMOCODE: TicketPercent,
  LEGAL_DOCUMENTS: FileText,
};

const KINDS = allValues<BroadcastButtonKind>()([
  "URL",
  "PROMOCODE",
  "MENU",
  "BUY",
  "RENEW",
  "SUBSCRIPTIONS",
  "DEVICES",
  "REFERRALS",
  "ENTER_PROMOCODE",
  "LEGAL_DOCUMENTS",
  "CLOSE",
  "SHARE_REFERRAL",
]);
// one "Bot section" item in the add menu, the section picked in the row
type SectionKind = Exclude<BroadcastButtonKind, "URL" | "PROMOCODE" | "CLOSE" | "SHARE_REFERRAL">;
const SECTION_KINDS = allValues<SectionKind>()([
  "MENU",
  "BUY",
  "RENEW",
  "SUBSCRIPTIONS",
  "DEVICES",
  "REFERRALS",
  "ENTER_PROMOCODE",
  "LEGAL_DOCUMENTS",
]);
const isSection = (kind: BroadcastButtonKind): kind is SectionKind =>
  (SECTION_KINDS as BroadcastButtonKind[]).includes(kind);
const ADD_KINDS = KINDS.filter((kind) => !isSection(kind) || kind === SECTION_KINDS[0]);

interface ButtonsEditorProps {
  form: EditorForm;
  onChange: (form: EditorForm) => void;
  activeLocale: string;
  promocodes: Promocode[];
  /** "−30% · until 31.10.2026 · up to 1000 activations" */
  disabled: boolean;
  /** one-time referral links are on, so no referral link goes out in a broadcast */
  referralLinksOff: boolean;
}

export function ButtonsEditor({
  form,
  onChange,
  activeLocale,
  promocodes,
  disabled,
  referralLinksOff,
}: ButtonsEditorProps) {
  const { t } = useTranslation();
  const labels = form.contents[activeLocale]?.button_labels ?? [];

  const hasPromocodeButton = form.buttons.some((button) => button.kind === "PROMOCODE");
  // a texts-only promocode: picked here only once a text uses it, or kept while one is set
  const textsUsePromocode = [
    ...Object.values(form.contents).map((content) => content.text),
    ...Object.values(form.email_contents).flatMap((content) => [content.subject, content.html]),
  ].some((text) => PROMOCODE_VARIABLE_RE.test(text));
  const usesReferralLink =
    form.buttons.some((button) => button.kind === "SHARE_REFERRAL") ||
    [
      ...Object.values(form.contents).map((content) => content.text),
      ...Object.values(form.email_contents).flatMap((content) => [content.subject, content.html]),
    ].some((text) => REFERRAL_LINK_VARIABLE_RE.test(text));
  const promocodeSelect = (
    <SelectDropdown
      value={form.promocode_id === null ? "" : String(form.promocode_id)}
      variant="well"
      size="compact"
      icon={Ticket}
      disabled={disabled}
      placeholder={t("broadcasts.editor.promocode.none")}
      options={[
        { value: "", label: t("broadcasts.editor.promocode.none") },
        ...promocodes.map((p) => ({ value: String(p.id), label: p.code })),
      ]}
      onChange={(value) => onChange({ ...form, promocode_id: value ? Number(value) : null })}
    />
  );

  // a pack emoji is the button's icon on every locale; a standard one goes into this locale's text
  const pickIcon = (index: number, picked: PickedEmoji) =>
    onChange(
      "glyph" in picked
        ? setButtonLabel(form, activeLocale, index, `${picked.glyph} ${labels[index] ?? ""}`.trim())
        : setButtonIcon(form, index, picked.customEmojiId),
    );

  const target = (index: number) => {
    const button = form.buttons[index];
    if (button.kind === "URL") {
      return (
        <Input
          type="text"
          value={button.url ?? ""}
          disabled={disabled}
          placeholder={t("common.urlPlaceholder")}
          onChange={(event) => onChange(setButtonUrl(form, index, event.target.value))}
          className="w-full"
        />
      );
    }
    // the broadcast has one promocode: every promocode button, and { $promocode }, open the same
    if (button.kind === "PROMOCODE") return promocodeSelect;
    if (isSection(button.kind)) {
      return (
        <SelectDropdown
          value={button.kind}
          variant="well"
          size="compact"
          icon={KIND_ICON[button.kind]}
          disabled={disabled}
          placeholder={t("broadcasts.editor.buttons.section")}
          options={SECTION_KINDS.map((kind) => ({
            value: kind,
            label: t(`broadcasts.editor.buttons.kind.${kind}`),
            icon: KIND_ICON[kind],
          }))}
          onChange={(value) => onChange(setButtonKind(form, index, value as BroadcastButtonKind))}
        />
      );
    }
    return (
      <span className="truncate px-3.5 text-sm text-muted-foreground">
        {t(`broadcasts.editor.buttons.target.${button.kind}`)}
      </span>
    );
  };

  return (
    <Section
      icon={MousePointerClick}
      title={t("broadcasts.editor.buttons.title")}
      description={t("broadcasts.editor.buttons.hint")}
      aside={
        !disabled && (
            <ActionMenu
              trigger={{ label: t("broadcasts.editor.buttons.add"), icon: Plus }}
              items={ADD_KINDS.map((kind) => ({
                label: isSection(kind)
                  ? t("broadcasts.editor.buttons.section")
                  : t(`broadcasts.editor.buttons.kind.${kind}`),
                icon: isSection(kind) ? PanelsTopLeft : KIND_ICON[kind],
                disabled: form.buttons.length >= MAX_BUTTONS,
                hint: t("broadcasts.editor.buttons.limit", { count: MAX_BUTTONS }),
                onClick: () => onChange(addButton(form, kind)),
              }))}
            />
        )
      }
    >
      {referralLinksOff && usesReferralLink && (
        <p className="mt-4 text-xs text-warning">{t("broadcasts.editor.buttons.referralLinksOff")}</p>
      )}
      {form.buttons.length === 0 ? (
        <div className="mt-4">
          <EmptyState icon={MousePointerClick} text={t("broadcasts.editor.buttons.empty")} />
        </div>
      ) : (
        // a list as settings rows look: a 60px pill per button; rounded, so the line between bends at its ends as a Row's does
        <SectionRows>
          {form.buttons.map((button, index) => (
            <div key={index} className={`${ROW_GRID_CLASSNAME} rounded-full px-3.5 py-3`}>
              <IconCircle icon={isSection(button.kind) ? PanelsTopLeft : KIND_ICON[button.kind]} />
              {/* narrow screens: the icon names the kind */}
              <span className="hidden truncate text-sm font-medium text-foreground sm:block">
                {isSection(button.kind)
                  ? t("broadcasts.editor.buttons.sectionShort")
                  : t(`broadcasts.editor.buttons.kind.${button.kind}`)}
              </span>
              <Input
                type="text"
                value={labels[index] ?? ""}
                disabled={disabled}
                maxLength={64}
                placeholder={t("broadcasts.editor.buttons.label")}
                onChange={(event) => onChange(setButtonLabel(form, activeLocale, index, event.target.value))}
                className="w-full"
                end={
                  <EmojiPicker
                    current={
                      button.icon_custom_emoji_id ? (
                        <EmojiThumbnail glyph="" customEmojiId={button.icon_custom_emoji_id} />
                      ) : null
                    }
                    disabled={disabled}
                    onPick={(picked) => pickIcon(index, picked)}
                    onClear={() => onChange(setButtonIcon(form, index, null))}
                  />
                }
              />
              {target(index)}
              <IconButton size="8" tone="danger" disabled={disabled} onClick={() => onChange(removeButton(form, index))}>
                <X className="size-4" />
              </IconButton>
            </div>
          ))}
        </SectionRows>
      )}

      {/* no promocode button: the broadcast's promocode still feeds { $promocode } in the texts */}
      {!hasPromocodeButton && (textsUsePromocode || form.promocode_id !== null) && (
        <div className="mt-4">
          <Field label={t("broadcasts.editor.promocode.label")}>{promocodeSelect}</Field>
        </div>
      )}
    </Section>
  );
}
