import type { ParseKeys } from "i18next";
import { useTranslation } from "react-i18next";

import type { PaymentGatewayType, PaymentMethodKind } from "@entities/gateways/api";
import { Collapse } from "@shared/ui/Collapse";
import { Field } from "@shared/ui/glass/Field";
import { Input } from "@shared/ui/glass/Input";
import { Switch } from "@shared/ui/glass/Switch";

/** A markup row's key: YooKassa's method, or ALL for the gateway as a whole. */
export type MarkupKey = PaymentMethodKind | "ALL";

// 0..500 with at most two decimals, a comma as good as a dot
const PERCENT_PATTERN = /^\d{1,3}([.,]\d{1,2})?$/;
const MAX_PERCENT = 500;

/** The percent an input holds, or null when it can't be saved; empty means none. */
export function parseMarkup(value: string): number | null {
  const trimmed = value.trim();
  if (trimmed === "") return 0;
  if (!PERCENT_PATTERN.test(trimmed)) return null;
  const percent = Number(trimmed.replace(",", "."));
  return percent <= MAX_PERCENT ? percent : null;
}

interface MarkupFieldsProps {
  gatewayType: PaymentGatewayType;
  // YooKassa's rows on the payment screen; any other gateway has one
  rows: MarkupKey[];
  value: (key: MarkupKey) => string;
  onChange: (key: MarkupKey, value: string) => void;
  // off: every markup of the gateway goes on Save
  on: boolean;
  onToggle: (on: boolean) => void;
  disabled: boolean;
}

export function MarkupFields({ gatewayType, rows, value, onChange, on, onToggle, disabled }: MarkupFieldsProps) {
  const { t } = useTranslation();
  const perMethod = gatewayType === "YOOKASSA";
  return (
    // a switch over its fields, as a gateway's own groups are
    <div className="flex flex-col gap-3 border-t border-tint/[0.08] pt-3">
      <div className="flex items-center gap-3 pr-0.5">
        <div className="min-w-0 flex-1">
          <p className="text-sm font-medium text-foreground">{t("settings.gateways.markup.title")}</p>
          <p className="text-xs text-muted-foreground">{t("settings.gateways.markup.hint")}</p>
        </div>
        <Switch checked={on} onChange={onToggle} disabled={disabled} />
      </div>
      <Collapse open={on} className="flex flex-col gap-3">
        {rows.map((key) => {
          const id = `gateway-${gatewayType}-markup-${key}`;
          const invalid = parseMarkup(value(key)) === null;
          return (
            <Field
              key={key}
              label={
                perMethod
                  ? t(`settings.gateways.choices.payment_methods.${key}` as ParseKeys)
                  : t("settings.gateways.markup.label")
              }
              htmlFor={id}
              info={perMethod && key === "ALL" ? t("settings.gateways.markup.allHint") : undefined}
              error={invalid ? t("settings.gateways.markup.invalid") : undefined}
            >
              <Input
                id={id}
                inputMode="decimal"
                autoComplete="off"
                placeholder="0"
                value={value(key)}
                onChange={(event) => onChange(key, event.target.value)}
                aria-invalid={invalid}
                suffix="%"
                disabled={disabled}
              />
            </Field>
          );
        })}
      </Collapse>
    </div>
  );
}
