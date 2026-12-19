import { closestCenter, DndContext, type DragEndEvent, KeyboardSensor, PointerSensor, useSensor, useSensors } from "@dnd-kit/core";
import {
  arrayMove,
  SortableContext,
  sortableKeyboardCoordinates,
  useSortable,
  verticalListSortingStrategy,
} from "@dnd-kit/sortable";
import { CSS } from "@dnd-kit/utilities";
import { GripVertical } from "lucide-react";
import { useState } from "react";

import { SectionRows } from "@shared/ui/glass/Section";
import { Switch } from "@shared/ui/glass/Switch";

interface OrderedChoicesFieldProps {
  options: string[];
  // the picked options, comma-separated, in order
  value: string;
  labelOf: (option: string) => string;
  iconOf?: (option: string) => string | undefined;
  onChange: (value: string) => void;
  disabled: boolean;
}

interface ChoiceRowProps {
  option: string;
  label: string;
  icon: string | undefined;
  checked: boolean;
  onToggle: (checked: boolean) => void;
  disabled: boolean;
}

function ChoiceRow({ option, label, icon, checked, onToggle, disabled }: ChoiceRowProps) {
  const { attributes, listeners, setNodeRef, setActivatorNodeRef, transform, transition, isDragging } = useSortable({
    id: option,
    disabled,
  });

  return (
    // a Row's geometry (60px pill, the handle 14px in, the switch 16px), set 14px past the fields
    // so the handle and the switch line up with the field's label and the switches above
    <div
      ref={setNodeRef}
      style={{ transform: CSS.Transform.toString(transform), transition }}
      className={`-mx-3.5 flex min-h-15 items-center gap-3 rounded-full pl-3.5 pr-4 ${isDragging ? "glass-control relative z-10" : ""}`}
    >
      {disabled ? (
        <span className="size-8 shrink-0" />
      ) : (
        <button
          ref={setActivatorNodeRef}
          type="button"
          {...attributes}
          {...listeners}
          className="flex size-8 shrink-0 cursor-grab touch-none items-center justify-center rounded-full bg-tint/[0.06] text-foreground/70 transition-colors hover:bg-tint/[0.1] hover:text-foreground active:cursor-grabbing"
        >
          <GripVertical className="size-4" />
        </button>
      )}
      {icon && <img src={icon} alt="" className={`size-5 shrink-0 object-contain ${checked ? "" : "opacity-50"}`} />}
      <span className={`min-w-0 flex-1 truncate text-sm ${checked ? "text-foreground" : "text-muted-foreground"}`}>
        {label}
      </span>
      <Switch checked={checked} onChange={onToggle} disabled={disabled} />
    </div>
  );
}

const split = (value: string) => value.split(",").filter((item) => item !== "");

export function OrderedChoicesField({ options, value, labelOf, iconOf, onChange, disabled }: OrderedChoicesFieldProps) {
  const picked = split(value);
  // picked ones first, as saved; the rest keep their place while the form is open
  const [order, setOrder] = useState(() => [
    ...picked.filter((option) => options.includes(option)),
    ...options.filter((option) => !picked.includes(option)),
  ]);
  const sensors = useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 4 } }),
    useSensor(KeyboardSensor, { coordinateGetter: sortableKeyboardCoordinates }),
  );
  const emit = (nextOrder: string[], nextPicked: string[]) =>
    onChange(nextOrder.filter((option) => nextPicked.includes(option)).join(","));

  const handleDragEnd = ({ active, over }: DragEndEvent) => {
    if (!over || active.id === over.id) return;
    const next = arrayMove(order, order.indexOf(String(active.id)), order.indexOf(String(over.id)));
    setOrder(next);
    emit(next, picked);
  };
  const toggle = (option: string, checked: boolean) =>
    emit(order, checked ? [...picked, option] : picked.filter((item) => item !== option));

  return (
    <DndContext sensors={sensors} collisionDetection={closestCenter} onDragEnd={handleDragEnd}>
      <SortableContext items={order} strategy={verticalListSortingStrategy}>
        <SectionRows flush>
          {order.map((option) => (
            <ChoiceRow
              key={option}
              option={option}
              label={labelOf(option)}
              icon={iconOf?.(option)}
              checked={picked.includes(option)}
              onToggle={(checked) => toggle(option, checked)}
              disabled={disabled}
            />
          ))}
        </SectionRows>
      </SortableContext>
    </DndContext>
  );
}
