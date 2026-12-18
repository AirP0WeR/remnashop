import type { HTMLMotionProps } from "motion/react";
import type { ReactNode } from "react";

import { GLASS_LIST_ROW_CLASS } from "@shared/ui/classes";
import { Pressable } from "@shared/ui/Pressable";

interface ListRowProps extends Omit<HTMLMotionProps<"button">, "children" | "className"> {
  /** the columns: the table's grid template (ROW_GRID_CLASSNAME...); layout only */
  className?: string;
  /** the one picked from the list (restore from S3): accent fill and outline */
  selected?: boolean;
  children?: ReactNode;
}

/** A table row that opens its details. Disabled (no permission to open): no hover, no ripple, default cursor. */
export function ListRow({ className = "", selected = false, children, ...props }: ListRowProps) {
  const fill = selected ? "bg-primary/10 ring-1 ring-inset ring-primary/35" : "enabled:hover:bg-tint/[0.04]";
  return (
    <Pressable
      className={`w-full text-left ${GLASS_LIST_ROW_CLASS} ${fill} disabled:cursor-default ${className}`}
      {...props}
    >
      {children}
    </Pressable>
  );
}
