import { useEffect, useRef, useState, type RefObject } from "react";

// ResizeObserver-driven so a dialog also eases when a tab's own content changes (sessions loading in)
export function useMeasuredHeight(): [RefObject<HTMLDivElement | null>, number | "auto"] {
  const ref = useRef<HTMLDivElement>(null);
  const [height, setHeight] = useState<number | "auto">("auto");

  useEffect(() => {
    const element = ref.current;
    if (!element) return;
    let shown: number | null = null;
    let isHeld = false;
    const update = (measured: number) => {
      // a tab swap passes through its spinner: hold the height until the data lands, or it bounces and comes back
      isHeld = shown !== null && element.querySelector("[data-spinner]") !== null;
      if (isHeld || measured === shown) return;
      shown = measured;
      setHeight(measured);
    };
    // border box: the measured element's own padding is part of the height to animate to
    const resizes = new ResizeObserver(([entry]) => update(Math.round(entry.borderBoxSize[0].blockSize)));
    // data as tall as the spinner it replaces resizes nothing, so the held height would stay
    const mutations = new MutationObserver(() => {
      if (isHeld) update(element.offsetHeight);
    });
    resizes.observe(element);
    mutations.observe(element, { childList: true, subtree: true });
    return () => {
      resizes.disconnect();
      mutations.disconnect();
    };
  }, []);

  return [ref, height];
}
