// SPDX-License-Identifier: AGPL-3.0-or-later
// Small helpers shared by the gear islands.
import { useEffect, useState } from 'react';
import { ApiError } from '../../lib/api.ts';

/** The message for a failed call: the catalogue's text for its kind, else the fallback. */
export function errorText(
  errors: Record<string, string>,
  error: unknown,
  fallback: string,
): string {
  const kind = error instanceof ApiError ? error.kind : 'unknown';
  // A validation error is the one the user can act on, so it keeps the specific sentence.
  if (kind === 'validation' || kind === 'unknown') return fallback;
  return errors[kind] ?? fallback;
}

/** `value`, but only after it has stopped changing for `ms`. */
export function useDebounced<T>(value: T, ms = 250): T {
  const [debounced, setDebounced] = useState(value);
  useEffect(() => {
    const timer = setTimeout(() => setDebounced(value), ms);
    return () => clearTimeout(timer);
  }, [value, ms]);
  return debounced;
}
