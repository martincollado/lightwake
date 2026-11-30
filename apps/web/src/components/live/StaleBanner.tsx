// SPDX-License-Identifier: AGPL-3.0-or-later
// «Iker cambió esta ficha mientras la editabas» (DESIGN.md §6f · E71a/E71b): a notice that never blocks
// the sheet, with «Ver cambios» (the safe way out, primary), «Sobrescribir» and «Descartar los míos»,
// and the per-field table with «Aplicar y guardar». Nothing is saved by itself.
import { GitCompareArrows, TriangleAlert, Upload } from 'lucide-react';
import { useState } from 'react';
import { fmt, type Messages } from '../../lib/i18n/index.ts';
import type { LivePeer } from '../../lib/live.ts';
import { firstName } from '../../lib/presence.ts';
import { type DiffRow, defaultChoices, overwriteNeedsConfirm } from '../../lib/stale.ts';
import { Button } from '../ui/button.tsx';
import { PresenceAvatar } from './PresenceAvatar.tsx';
import { useNow } from './useLive.ts';

type Choice = 'mine' | 'theirs';

const list = (labels: readonly string[]) =>
  new Intl.ListFormat(
    typeof document === 'undefined' ? 'es' : document.documentElement.lang || 'es',
    {
      style: 'long',
      type: 'conjunction',
    },
  ).format(labels.map((l) => `«${l}»`));

export default function StaleBanner({
  copy,
  who,
  since,
  rows,
  unsaved,
  busy = false,
  onApply,
  onOverwrite,
  onDiscard,
  avatarLabel,
}: {
  copy: Messages['live']['stale'];
  /** Who changed it, when the live socket knows; «Alguien» otherwise. */
  who: LivePeer | null;
  /** When the clash was found (ms), for «hace 12 s». */
  since: number;
  rows: readonly DiffRow[];
  /** Names of the fields you have changed and not saved. */
  unsaved: readonly string[];
  busy?: boolean;
  /** Per-field choice (the sheet that knows the row as you read it). Without it the table only shows. */
  onApply?: (choices: Record<string, Choice>) => void;
  onOverwrite: () => void;
  onDiscard: () => void;
  avatarLabel: string;
}) {
  const [open, setOpen] = useState(false);
  const [sure, setSure] = useState(false);
  const [choices, setChoices] = useState<Record<string, Choice>>(() => defaultChoices(rows));
  const now = useNow(true, 1000);
  const name = who ? firstName(who.name) : copy.someone;
  const ago = fmt(copy.ago, { n: Math.max(0, Math.round((now - since) / 1000)) });
  const theirFields = rows.filter((r) => r.status !== 'mine').map((r) => r.label);
  const keep = (key: string): Choice => choices[key] ?? 'mine';
  const confirmFields = rows.filter((r) => r.status === 'theirs').map((r) => r.label);

  return (
    <div className="flex flex-col gap-3" data-testid="stale-banner">
      <div
        role="alert"
        className="border-border bg-surface relative flex flex-wrap items-center gap-x-4 gap-y-3 overflow-hidden rounded-lg border py-3 pr-3 pl-5"
      >
        <span className="bg-warn absolute inset-y-0 left-0 w-[3px]" aria-hidden="true" />
        <TriangleAlert className="text-warn size-5 shrink-0" aria-hidden="true" />
        <div className="min-w-[16rem] flex-1">
          <p className="text-fg flex flex-wrap items-baseline gap-2 text-sm font-semibold">
            {fmt(copy.title, { name })}
            <span className="label-mono">{ago}</span>
          </p>
          <p className="text-fg-muted text-[0.8125rem]">
            {theirFields.length > 0 ? `${fmt(copy.changed, { fields: list(theirFields) })} ` : ''}
            {unsaved.length > 0 ? `${fmt(copy.unsaved, { fields: list(unsaved) })} ` : ''}
            {copy.keepEditing}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Button type="button" size="sm" onClick={() => setOpen((v) => !v)}>
            <GitCompareArrows aria-hidden="true" />
            {open ? copy.hide : copy.view}
          </Button>
          {sure ? (
            <Button type="button" variant="outline" size="sm" disabled={busy} onClick={onOverwrite}>
              {copy.overwriteYes}
            </Button>
          ) : (
            <Button
              type="button"
              variant="outline"
              size="sm"
              disabled={busy}
              onClick={() => (overwriteNeedsConfirm(rows) ? setSure(true) : onOverwrite())}
            >
              <Upload aria-hidden="true" />
              {copy.overwrite}
            </Button>
          )}
          <Button type="button" variant="ghost" size="sm" disabled={busy} onClick={onDiscard}>
            {copy.discard}
          </Button>
        </div>
        {sure ? (
          <p className="text-warn w-full text-[0.8125rem]" role="status">
            {fmt(copy.overwriteSure, { name, fields: list(confirmFields) })}
          </p>
        ) : null}
      </div>
      {open ? (
        <div
          className="border-border bg-surface overflow-hidden rounded-lg border"
          data-testid="stale-diff"
        >
          <div className="border-border flex items-center gap-3 border-b px-4 py-3">
            {who ? (
              <PresenceAvatar
                id={who.user}
                name={who.name}
                image={who.image}
                color={who.color}
                size={24}
                label={avatarLabel}
              />
            ) : null}
            <span className="text-sm font-semibold">{fmt(copy.panelTitle, { name, ago })}</span>
            {onApply ? <span className="label-mono ml-auto">{copy.chooseByField}</span> : null}
          </div>
          {rows.length === 0 ? (
            <p className="text-fg-muted px-4 py-3 text-sm">{copy.same}</p>
          ) : (
            <table className="w-full border-collapse text-left text-sm">
              <thead>
                <tr className="border-border label-mono border-b">
                  <th className="px-4 py-2 font-normal">{copy.columnField}</th>
                  <th className="px-2 py-2 font-normal">{copy.columnMine}</th>
                  <th className="px-2 py-2 font-normal">{fmt(copy.columnTheirs, { name })}</th>
                  {onApply ? <th className="px-2 py-2 font-normal">{copy.columnKeeps}</th> : null}
                </tr>
              </thead>
              <tbody>
                {rows.map((row) => (
                  <tr
                    key={row.key}
                    className={`border-border border-b last:border-b-0 ${row.status === 'conflict' ? 'bg-surface-2' : ''}`}
                    data-status={row.status}
                  >
                    <td className="px-4 py-3 align-top">
                      <span className="label-mono block">{row.label}</span>
                      {row.status === 'conflict' ? (
                        <span className="label-mono text-warn mt-1 inline-flex items-center gap-1">
                          <TriangleAlert className="size-3" aria-hidden="true" />
                          {copy.conflict}
                        </span>
                      ) : null}
                    </td>
                    <td className="px-2 py-3 align-top break-words">{row.mine}</td>
                    <td className="px-2 py-3 align-top break-words">{row.theirs}</td>
                    {onApply ? (
                      <td className="px-2 py-3 align-top">
                        <fieldset className="m-0 flex border-0 p-0" aria-label={row.label}>
                          {(['mine', 'theirs'] as const).map((side) => (
                            <label
                              key={side}
                              className={`border-control-border cursor-pointer border px-2.5 py-1 text-[0.8125rem] first:rounded-l-md last:rounded-r-md ${keep(row.key) === side ? 'border-accent bg-accent-soft text-fg' : 'text-fg-muted'}`}
                            >
                              <input
                                type="radio"
                                className="sr-only"
                                name={`keep-${row.key}`}
                                checked={keep(row.key) === side}
                                onChange={() => setChoices((c) => ({ ...c, [row.key]: side }))}
                              />
                              {side === 'mine' ? copy.keepMine : fmt(copy.keepTheirs, { name })}
                            </label>
                          ))}
                        </fieldset>
                      </td>
                    ) : null}
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          <div className="border-border flex flex-wrap items-center justify-end gap-3 border-t px-4 py-3">
            {onApply ? <p className="text-fg-muted mr-auto text-xs">{copy.nothingSaved}</p> : null}
            <Button type="button" variant="ghost" size="sm" onClick={() => setOpen(false)}>
              {copy.hide}
            </Button>
            {onApply ? (
              <Button
                type="button"
                size="sm"
                disabled={busy}
                onClick={() => onApply(Object.fromEntries(rows.map((r) => [r.key, keep(r.key)])))}
              >
                {copy.apply}
              </Button>
            ) : null}
          </div>
        </div>
      ) : null}
    </div>
  );
}
