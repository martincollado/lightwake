// SPDX-License-Identifier: AGPL-3.0-or-later
// The drag handle on the panel's left edge: a vertical separator you can drag with the pointer or
// move with the keyboard (←/→, Shift for big steps, Home/End), and reset with a double click. The
// store keeps the width; this component only turns input into widths (panelWidth.ts).
import { type KeyboardEvent, type PointerEvent, useRef, useState } from 'react';
import { fmt, type Messages } from '../../lib/i18n/index.ts';
import { cn } from '../../lib/utils.ts';
import { assistant } from './assistantStore.ts';
import { MIN_WIDTH, maxWidth, widthAfterKey, widthFromDrag } from './panelWidth.ts';

type Copy = Messages['assistant']['chat']['width'];

export function PanelResizer({
  width,
  viewport,
  copy,
}: {
  width: number;
  viewport: number;
  copy: Copy;
}) {
  const drag = useRef<{ x: number; width: number } | null>(null);
  const [dragging, setDragging] = useState(false);

  const onPointerDown = (event: PointerEvent<HTMLDivElement>) => {
    if (event.button !== 0) return;
    event.currentTarget.setPointerCapture(event.pointerId);
    drag.current = { x: event.clientX, width };
    setDragging(true);
  };
  const onPointerMove = (event: PointerEvent<HTMLDivElement>) => {
    const start = drag.current;
    if (start) assistant.setWidth(widthFromDrag(start.width, start.x, event.clientX, viewport));
  };
  const end = (event: PointerEvent<HTMLDivElement>) => {
    if (!drag.current) return;
    drag.current = null;
    setDragging(false);
    if (event.currentTarget.hasPointerCapture(event.pointerId)) {
      event.currentTarget.releasePointerCapture(event.pointerId);
    }
    // Saved once, when the drag ends, not on every move.
    assistant.commitWidth();
  };
  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    const next = widthAfterKey(event.key, event.shiftKey, width, viewport);
    if (next === null) return;
    event.preventDefault();
    assistant.setWidth(next);
    assistant.commitWidth();
  };

  return (
    // A separator that can be focused and moved is an interactive widget (ARIA window splitter).
    // biome-ignore lint/a11y/useSemanticElements: the splitter pattern is a focusable separator
    <div
      role="separator"
      aria-orientation="vertical"
      aria-label={copy.label}
      aria-valuenow={width}
      aria-valuemin={MIN_WIDTH}
      aria-valuemax={maxWidth(viewport)}
      aria-valuetext={fmt(copy.valueText, { px: width })}
      title={copy.resizeHint}
      tabIndex={0}
      onPointerDown={onPointerDown}
      onPointerMove={onPointerMove}
      onPointerUp={end}
      onPointerCancel={end}
      onKeyDown={onKeyDown}
      onDoubleClick={() => assistant.resetWidth()}
      className={cn(
        'group absolute inset-y-0 left-0 z-10 w-3 -translate-x-1/2 cursor-col-resize touch-none outline-none',
      )}
    >
      <span
        aria-hidden="true"
        className={cn(
          'group-hover:bg-accent group-focus-visible:bg-accent mx-auto block h-full w-0.5 transition-colors',
          dragging ? 'bg-accent' : 'bg-transparent',
        )}
      />
    </div>
  );
}
