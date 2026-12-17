import { Switch } from "@shared/ui/glass/Switch";

interface StatusSwitchProps {
  /** the draft */
  checked: boolean;
  onChange: (checked: boolean) => void;
  /** the stored value: the tint and the label follow it, not the draft, until Save */
  saved: boolean;
  /** the stored state in words: "Enabled" / "Disabled", the card's own grammar */
  label: string;
  disabled?: boolean;
  /** phone: the rest of the header's line, the switch at its end */
  fillOnPhone?: boolean;
}

/** A section header's on/off for the whole card: StatusPill's tint and dot with the Switch inside, so the
 *  state and its control are one thing. The switch is the draft, the label what is stored. */
export function StatusSwitch({ checked, onChange, saved, label, disabled = false, fillOnPhone = false }: StatusSwitchProps) {
  return (
    <span
      className={`flex h-9 shrink-0 items-center gap-2.5 rounded-full pl-3.5 pr-1 text-sm font-medium transition-colors ${
        fillOnPhone ? "max-md:flex-1 max-md:justify-between" : ""
      } ${
        saved ? "bg-success/15 text-success" : "bg-warning/15 text-warning"
      }`}
    >
      <span className="flex items-center gap-1.5">
        <span className="size-1.5 shrink-0 rounded-full bg-current" />
        {label}
      </span>
      <Switch checked={checked} onChange={onChange} disabled={disabled} />
    </span>
  );
}
