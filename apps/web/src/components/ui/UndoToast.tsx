// SPDX-License-Identifier: AGPL-3.0-or-later
// A change applied at once, with its way back. It leaves on its own, but not while it has the focus
// or the pointer.
import { X } from 'lucide-react';
import { useEffect, useState } from 'react';
import { createPortal } from 'react-dom';
import { Button } from './button.tsx';

export const UNDO_MS = 10_000;

export default function UndoToast({
  message,
  undoLabel,
  closeLabel,
  busy,
  onUndo,
  onClose,
  offset = 0,
}: {
  message: string;
  undoLabel: string;
  closeLabel: string;
  busy?: boolean;
  onUndo: () => void;
  onClose: () => void;
  /** Height of what is already pinned to the bottom, so the two stack. */
  offset?: number;
}) {
  const [held, setHeld] = useState(false);
  useEffect(() => {
    if (held) return;
    const timer = setTimeout(onClose, UNDO_MS);
    return () => clearTimeout(timer);
  }, [held, onClose]);
  // Drawn in the body: inside a size container, Safari pins «fixed» to the container.
  return createPortal(
    // biome-ignore lint/a11y/noStaticElementInteractions: only pauses the timer while in use.
    <div
      style={offset ? { bottom: offset + 8 } : undefined}
      className="fixed inset-x-3 bottom-[max(0.75rem,env(safe-area-inset-bottom))] z-40 mx-auto flex max-w-md items-center gap-2 rounded-md border border-control-border bg-surface py-1.5 pr-1.5 pl-4 text-sm shadow-[0_20px_60px_rgb(0_0_0/0.5)]"
      onPointerEnter={() => setHeld(true)}
      onPointerLeave={() => setHeld(false)}
      onFocus={() => setHeld(true)}
      onBlur={() => setHeld(false)}
    >
      <p role="status" className="min-w-0 flex-1 break-words">
        {message}
      </p>
      <Button type="button" variant="secondary" size="sm" disabled={busy} onClick={onUndo}>
        {undoLabel}
      </Button>
      <Button type="button" variant="ghost" size="icon" aria-label={closeLabel} onClick={onClose}>
        <X aria-hidden="true" />
      </Button>
    </div>,
    document.body,
  );
}
