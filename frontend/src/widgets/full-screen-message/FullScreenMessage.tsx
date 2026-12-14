import type { LucideIcon } from "lucide-react";
import type { ReactNode } from "react";

import { BrandMark } from "@entities/appearance/BrandMark";
import { useBrandName } from "@entities/appearance/use-appearance";
import { EYEBROW_TYPE_CLASS, MESSAGE_TITLE_CLASS } from "@shared/ui/classes";
import { LanguagePicker } from "@widgets/language-picker/LanguagePicker";

const TONE_CLASS = {
  primary: "text-primary",
  error: "text-error",
} as const;

interface FullScreenMessageProps {
  icon: LucideIcon;
  /** primary for "nothing here", error for failures */
  tone: keyof typeof TONE_CLASS;
  /** drawn huge in place of the icon */
  code?: string;
  eyebrow: string;
  title: string;
  description: string;
  actions: ReactNode;
  /** under the actions: links onward, details */
  children?: ReactNode;
}

// Standalone screen outside the dashboard chrome: 404 and the error screens. The code (or the icon) centered in the left half,
// the text and actions the right one; stacked and centered on a phone.
export function FullScreenMessage({ icon: Icon, tone, code, eyebrow, title, description, actions, children }: FullScreenMessageProps) {
  const brandName = useBrandName();

  return (
    <div className="relative flex min-h-screen flex-col px-4 md:px-0">
      <div className="flex items-center justify-between py-4 pt-[calc(1rem+env(safe-area-inset-top))] md:px-10">
        <div className="flex items-center gap-2 text-sm font-semibold text-foreground">
          <BrandMark className="size-7 shrink-0 text-primary" />
          {brandName}
        </div>
        <LanguagePicker />
      </div>

      <div className="grid w-full flex-1 content-center items-center gap-8 pb-16 md:grid-cols-2 md:gap-0">
        <div
          className={`flex select-none justify-center font-mono font-black leading-none tracking-tighter [text-shadow:0_0_80px_currentColor] ${TONE_CLASS[tone]}`}
        >
          {code ? (
            <span className="text-8xl md:text-[15rem]">{code}</span>
          ) : (
            <Icon className="size-28 drop-shadow-[0_0_40px_currentColor] md:size-72" strokeWidth={1.25} />
          )}
        </div>

        <div className="flex flex-col items-center gap-5 text-center md:items-start md:border-l md:border-white/10 md:max-w-xl md:pl-12 md:text-left">
          <span className={`${EYEBROW_TYPE_CLASS} ${TONE_CLASS[tone]}`}>{eyebrow}</span>
          <h1 className={`${MESSAGE_TITLE_CLASS} md:text-4xl`}>{title}</h1>
          <p className="max-w-md text-base text-muted-foreground">{description}</p>
          <div className="flex flex-wrap justify-center gap-2 md:justify-start">{actions}</div>
          {children}
        </div>
      </div>
    </div>
  );
}
