// SPDX-License-Identifier: AGPL-3.0-or-later
// Pieces every Ajustes form shares (E90): feedback line, the footer with its actions (primary
// last), an input with its unit inside, and the save call with its outcome in words.
import type * as React from 'react';
import { type ReactNode, useState } from 'react';
import { ApiError, browserApi } from '../../lib/api.ts';
import type { Messages } from '../../lib/i18n/index.ts';
import type { SettingsSection } from '../../lib/types.ts';
import { Input } from '../ui/input.tsx';

export type SettingsCopy = Pick<Messages, 'settings' | 'common' | 'errors'>;
export type Message = { tone: 'ok' | 'error'; text: string } | null;

export function Feedback({ message }: { message: Message }) {
  if (!message) return null;
  return (
    <p
      role={message.tone === 'error' ? 'alert' : 'status'}
      className={message.tone === 'error' ? 'text-destructive text-sm' : 'text-ok text-sm'}
    >
      {message.text}
    </p>
  );
}

/** The bottom of every form: feedback on the left, actions (primary last) on the right. */
export function FormFooter({
  canEdit,
  message,
  ownerOnly,
  children,
}: {
  canEdit: boolean;
  message: Message;
  ownerOnly: string;
  children: ReactNode;
}) {
  return (
    <div className="flex flex-wrap items-center justify-end gap-3">
      <div className="mr-auto min-w-0">
        {canEdit ? (
          <Feedback message={message} />
        ) : (
          <p className="text-fg-muted text-sm">{ownerOnly}</p>
        )}
      </div>
      {canEdit ? children : null}
    </div>
  );
}

/** An input with its unit inside, on the right. */
export function UnitInput({
  unit,
  padClass,
  ...props
}: React.ComponentProps<typeof Input> & { unit: string; padClass: string }) {
  return (
    <div className="relative">
      <Input {...props} className={`data-mono ${padClass} ${props.className ?? ''}`} />
      <span className="text-fg-muted pointer-events-none absolute inset-y-0 right-3 flex items-center text-xs whitespace-nowrap">
        {unit}
      </span>
    </div>
  );
}

/** Saves one section and reports the outcome in the person's language. */
export function useSave(copy: SettingsCopy) {
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<Message>(null);
  async function save(section: SettingsSection, body: unknown): Promise<boolean> {
    setBusy(true);
    setMessage(null);
    try {
      await browserApi().putSettings(section, body);
      setMessage({ tone: 'ok', text: copy.common.saved });
      return true;
    } catch (error) {
      const kind = error instanceof ApiError ? error.kind : 'unknown';
      setMessage({ tone: 'error', text: copy.errors[kind] ?? copy.settings.saveFailed });
      return false;
    } finally {
      setBusy(false);
    }
  }
  return { busy, message, setMessage, save };
}
