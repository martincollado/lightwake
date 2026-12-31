// SPDX-License-Identifier: AGPL-3.0-or-later
// Leaving a form that saves itself: what is waiting is saved first. When it cannot be, the form
// stays and offers a second way out that says it gives the change up.
import { type RefObject, useCallback, useEffect, useState } from 'react';

/** How a parent asks the open form whether it may be taken off the screen. */
export type LeaveRef = RefObject<(() => Promise<boolean>) | null>;

export function useLeaveGuard(
  controller: { flush: () => Promise<boolean>; discard: () => void },
  ref?: LeaveRef,
) {
  const [unsaved, setUnsaved] = useState(false);
  const leave = useCallback(async () => {
    const saved = await controller.flush();
    setUnsaved(!saved);
    return saved;
  }, [controller]);
  useEffect(() => {
    if (!ref) return;
    ref.current = leave;
    return () => {
      if (ref.current === leave) ref.current = null;
    };
  }, [ref, leave]);
  const discard = useCallback(() => {
    controller.discard();
    setUnsaved(false);
  }, [controller]);
  return { unsaved, leave, discard };
}

export const mayLeave = (ref: LeaveRef): Promise<boolean> =>
  ref.current ? ref.current() : Promise.resolve(true);
