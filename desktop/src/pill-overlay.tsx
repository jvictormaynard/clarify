import { useLayoutEffect, useRef, useState, type ReactElement } from "react";

/** Keep an outgoing surface painted, but release focus and native input immediately. */
export function PillOverlay({ children }: { children: ReactElement | false | null | undefined | "" }) {
  const wrapper = useRef<HTMLDivElement>(null);
  const last = useRef<ReactElement | null>(null);
  const [mounted, setMounted] = useState(false);
  useLayoutEffect(() => {
    if (children) {
      last.current = children;
      setMounted(true);
      return;
    }
    const surface = wrapper.current?.firstElementChild;
    if (!surface) return;
    const fade = surface.getAnimations().find(a => a instanceof CSSTransition && a.transitionProperty === "opacity");
    let cancelled = false;
    const remove = () => {
      if (cancelled) return;
      last.current = null;
      setMounted(false);
    };
    if (fade) void fade.finished.then(remove, remove);
    else remove();
    return () => { cancelled = true; };
  }, [children]);
  if (!children && !mounted) return null;
  return <div className="pill-overlay" ref={wrapper} inert={!children} aria-hidden={!children}>
    {children || last.current}
  </div>;
}
