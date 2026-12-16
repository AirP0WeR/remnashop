import { useCallback, useEffect, useRef } from "react";

/** Lets a plain mouse wheel scroll a horizontal strip (by default only
 * trackpads and shift+wheel do). React's onWheel is passive and ignores
 * preventDefault(), hence addEventListener with `{ passive: false }`.
 *
 * A callback ref: the strip may mount long after the hook (the emoji picker's
 * tabs exist only while its popover is open). */
export function useHorizontalWheelScroll<T extends HTMLElement>() {
  const detach = useRef<(() => void) | null>(null);

  useEffect(() => () => detach.current?.(), []);

  return useCallback((el: T | null) => {
    detach.current?.();
    detach.current = null;
    if (!el) return;

    const onWheel = (event: WheelEvent) => {
      const maxLeft = el.scrollWidth - el.clientWidth;
      if (maxLeft <= 0) return;
      // a sideways trackpad swipe comes as deltaX, a plain wheel as deltaY
      const isSideways = Math.abs(event.deltaX) > Math.abs(event.deltaY);
      const delta = isSideways ? event.deltaX : event.deltaY;
      // at the edge a plain wheel goes on to the page; a sideways swipe doesn't, Safari would navigate back.
      // 1px: scrollLeft is fractional on scaled displays
      const isAtEdge = delta < 0 ? el.scrollLeft <= 0 : el.scrollLeft >= maxLeft - 1;
      if (isAtEdge && !isSideways) return;
      event.preventDefault();
      el.scrollLeft += delta;
    };

    el.addEventListener("wheel", onWheel, { passive: false });
    detach.current = () => el.removeEventListener("wheel", onWheel);
  }, []);
}
