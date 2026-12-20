import type { ReactNode } from "react";

/** Two cards side by side; a lone card spans the row. */
export function PairRow({ className, children }: { className: string; children: ReactNode }) {
  return (
    // not on the grid itself: Safari 16.0 sizes a container's own auto-fit columns to 0
    <div className="@container max-md:contents">
      <div className={`grid grid-cols-[repeat(auto-fit,minmax(min(100%,440px),1fr))] gap-5 max-md:contents ${className}`}>{children}</div>
    </div>
  );
}

/** In a PairRow: side by side (2 × 440 + gap) the card takes its neighbour's height and
 *  scrolls inside; stacked it grows. The card needs className="min-h-0 flex-1" and a scrolling body. */
export function FollowHeight({ children }: { children: ReactNode }) {
  return (
    <div className="relative flex flex-col">
      <div className="flex flex-1 flex-col @min-[900px]:absolute @min-[900px]:inset-0">{children}</div>
    </div>
  );
}
