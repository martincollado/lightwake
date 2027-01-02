// SPDX-License-Identifier: AGPL-3.0-or-later
// The bar pinned to the bottom for what is selected: it stays within its list on a wide screen,
// takes the whole width on a phone, reports its height (toasts stack above it) and hears Escape.
import { type ReactNode, type RefObject, useLayoutEffect, useState } from 'react';
import { createPortal } from 'react-dom';

/** Left and right edges of the list on a wide screen; on a phone the bar takes the whole width. */
function useEdges(within: RefObject<HTMLElement | null>) {
  const [edges, setEdges] = useState<{ left: number; right: number } | undefined>();
  useLayoutEffect(() => {
    const element = within.current;
    if (!element) return;
    const measure = () => {
      const box = element.getBoundingClientRect();
      const wide = window.matchMedia('(min-width: 640px)').matches;
      setEdges(
        wide
          ? { left: box.left, right: document.documentElement.clientWidth - box.right }
          : undefined,
      );
    };
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(element);
    window.addEventListener('resize', measure);
    return () => {
      observer.disconnect();
      window.removeEventListener('resize', measure);
    };
  }, [within]);
  return edges;
}

export default function BulkShell({
  ref,
  label,
  busy,
  within,
  onHeight,
  onEscape,
  children,
}: {
  ref: RefObject<HTMLElement | null>;
  label: string;
  busy: boolean;
  /** The list the bar belongs to: on a wide screen it stays within it, clear of the sidebar. */
  within: RefObject<HTMLElement | null>;
  onHeight: (height: number) => void;
  onEscape: () => void;
  children: ReactNode;
}) {
  const edges = useEdges(within);

  useLayoutEffect(() => {
    const element = ref.current;
    if (!element) return;
    // what it takes from the bottom edge: on a wide screen it floats, and the gap counts too
    const report = () =>
      onHeight(element.offsetHeight + (Number.parseFloat(getComputedStyle(element).bottom) || 0));
    report();
    const observer = new ResizeObserver(report);
    observer.observe(element);
    return () => {
      observer.disconnect();
      onHeight(0);
    };
  }, [ref, onHeight]);

  return createPortal(
    <section
      ref={ref}
      aria-label={label}
      aria-busy={busy}
      style={edges}
      onKeyDown={(event) => {
        if (event.key !== 'Escape' || event.defaultPrevented) return;
        event.preventDefault();
        onEscape();
      }}
      className="@container fixed inset-x-0 bottom-0 z-30 mx-auto flex max-h-[85dvh] flex-col border-t border-control-border bg-surface pb-[env(safe-area-inset-bottom)] shadow-[0_-10px_40px_rgb(0_0_0/0.35)] sm:bottom-3 sm:max-w-[52rem] sm:rounded-lg sm:border"
    >
      {children}
    </section>,
    document.body,
  );
}
