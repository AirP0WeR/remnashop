import { PillTabs } from "@shared/ui/PillTabs";
import { SegmentedPills } from "@shared/ui/SegmentedPills";
import type { SegmentedPillsOption } from "@shared/ui/SegmentedPills";
import { SelectDropdown } from "@shared/ui/SelectDropdown";

/** A card header's view switch: pills on desktop, a dropdown chip on a phone, where the pills would push
 *  the header onto a second line. */
export function CardSwitch<T extends string | number>({
  value,
  onChange,
  options,
  tabs = false,
}: {
  value: T;
  onChange: (value: T) => void;
  options: SegmentedPillsOption<T>[];
  /** desktop shows PillTabs, the settings capsule, instead of the compact pills */
  tabs?: boolean;
}) {
  const pick = (picked: string) => {
    const option = options.find((candidate) => String(candidate.value) === picked);
    if (option) onChange(option.value);
  };
  return (
    <>
      <div className="max-md:hidden">
        {tabs ? (
          <PillTabs
            activeKey={String(value)}
            onSelect={pick}
            items={options.map((option) => ({ key: String(option.value), label: option.label }))}
          />
        ) : (
          <SegmentedPills compact value={value} onChange={onChange} options={options} />
        )}
      </div>
      <div className="md:hidden">
        <SelectDropdown
          size="compact"
          glassPopover
          align="right"
          value={String(value)}
          placeholder=""
          options={options.map((option) => ({ value: String(option.value), label: option.label }))}
          onChange={pick}
        />
      </div>
    </>
  );
}
