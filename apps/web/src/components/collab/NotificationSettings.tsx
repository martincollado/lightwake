// SPDX-License-Identifier: AGPL-3.0-or-later
// Ajustes → Notificaciones (DESIGN.md §6g · E78d): one row per type with two switches, «En la app»
// and «Por correo», each with a written Sí/No besides the colour. Yours alone, saved when you
// change it. The spend-request row is locked to the app. The email switches work only when the
// instance has SMTP configured (`emailEnabled`); otherwise they stay off and the screen says why.
import { Bell, Info, Lock, Mail } from 'lucide-react';
import { useEffect, useMemo, useState } from 'react';
import { browserApi } from '../../lib/api.ts';
import type { NotificationKind, NotificationPref } from '../../lib/collab.ts';
import { cn } from '../../lib/utils.ts';
import { type CollabCopy, errorText } from './shared.ts';

function Switch({
  checked,
  disabled,
  label,
  visibleLabel,
  copy,
  onChange,
}: {
  checked: boolean;
  disabled?: boolean;
  label: string;
  /** The column name, written beside the switch on a narrow container only. */
  visibleLabel: string;
  copy: CollabCopy;
  onChange: (on: boolean) => void;
}) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={label}
      disabled={disabled}
      onClick={() => onChange(!checked)}
      className="focus-visible:ring-accent inline-flex min-h-11 items-center gap-2.5 rounded-full outline-none focus-visible:ring-2 disabled:opacity-60"
    >
      <span
        aria-hidden="true"
        className={cn(
          'relative inline-block h-5 w-9 shrink-0 rounded-full border transition-colors',
          checked ? 'border-accent bg-accent' : 'border-control-border bg-surface-2',
        )}
      >
        <span
          className={cn(
            'absolute top-0.5 size-3.5 rounded-full transition-all',
            checked ? 'bg-accent-fg left-[1.125rem]' : 'bg-fg-muted left-0.5',
          )}
        />
      </span>
      <span aria-hidden="true" className="text-sm">
        {checked ? copy.settings.on : copy.settings.off}
      </span>
      <span aria-hidden="true" className="text-fg-muted text-xs @2xl:hidden">
        {visibleLabel}
      </span>
    </button>
  );
}

const ROW = '@2xl:grid-cols-[minmax(0,1fr)_9.5rem_9.5rem]';

export default function NotificationSettings({
  copy,
  initial,
  emailEnabled,
}: {
  copy: CollabCopy;
  initial: NotificationPref[];
  emailEnabled: boolean;
}) {
  const api = useMemo(() => browserApi(), []);
  const [prefs, setPrefs] = useState(initial);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState<NotificationKind | null>(null);
  useEffect(() => {
    if (!saved) return;
    const timer = setTimeout(() => setSaved(null), 2500);
    return () => clearTimeout(timer);
  }, [saved]);
  const t = copy.settings;

  const change = async (kind: NotificationKind, patch: { in_app?: boolean; email?: boolean }) => {
    const before = prefs;
    setPrefs((cur) => cur.map((p) => (p.kind === kind ? { ...p, ...patch } : p)));
    setError(null);
    try {
      const done = await api.setNotificationPref(kind, patch);
      setPrefs((cur) => cur.map((p) => (p.kind === kind ? done : p)));
      setSaved(kind);
    } catch (e) {
      setPrefs(before);
      setError(errorText(e, copy));
    }
  };

  return (
    <div className="@container flex flex-col gap-4">
      <div className="border-border bg-surface overflow-hidden rounded-lg border">
        <div
          aria-hidden="true"
          className={cn(
            'border-border bg-surface-2 text-fg-muted hidden grid-cols-1 items-center gap-3 border-b px-5 py-3 text-sm @2xl:grid',
            ROW,
          )}
        >
          <span>{t.kind}</span>
          <span className="inline-flex items-center gap-2">
            <Bell className="size-4" aria-hidden="true" />
            {t.inApp}
          </span>
          <span className="inline-flex items-center gap-2">
            <Mail className="size-4" aria-hidden="true" />
            {t.email}
          </span>
        </div>
        <ul className="divide-border divide-y">
          {prefs.map((p) => (
            <li
              key={p.kind}
              data-kind={p.kind}
              className={cn('grid grid-cols-1 items-center gap-x-3 gap-y-0.5 px-5 py-3', ROW)}
            >
              <div className="min-w-0 py-1">
                <p className="flex items-center gap-2 text-sm font-medium">
                  {t.kindNames[p.kind]}
                  {p.locked ? (
                    <>
                      <Lock className="text-fg-muted size-3.5" aria-hidden="true" />
                      <span className="sr-only">{t.lockedHint}</span>
                    </>
                  ) : null}
                </p>
                <p className="text-fg-muted text-xs">{t.kindsHelp[p.kind]}</p>
                {saved === p.kind ? (
                  <p role="status" className="text-ok text-xs">
                    {t.saved}
                  </p>
                ) : null}
              </div>
              <Switch
                checked={p.locked ? true : p.in_app}
                disabled={p.locked}
                label={`${t.kindNames[p.kind]} · ${t.inApp}`}
                visibleLabel={t.inApp}
                copy={copy}
                onChange={(on) => void change(p.kind, { in_app: on })}
              />
              <Switch
                checked={emailEnabled && p.email}
                disabled={!emailEnabled}
                label={`${t.kindNames[p.kind]} · ${t.email}`}
                visibleLabel={t.email}
                copy={copy}
                onChange={(on) => void change(p.kind, { email: on })}
              />
            </li>
          ))}
        </ul>
      </div>
      <ul className="text-fg-muted flex flex-col gap-1.5 text-sm">
        {[t.noteApprovals, emailEnabled ? t.emailOn : t.noteEmail].map((note) => (
          <li key={note} className="flex items-start gap-2.5">
            <Info className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
            {note}
          </li>
        ))}
      </ul>
      {error ? (
        <p role="alert" className="text-destructive text-sm">
          {error}
        </p>
      ) : null}
    </div>
  );
}
