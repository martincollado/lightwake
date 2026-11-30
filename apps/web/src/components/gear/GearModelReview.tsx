// SPDX-License-Identifier: AGPL-3.0-or-later
// The review of a proposed spec sheet (ADR-031 §6 bis): field, editable value, source, confidence.
// A regulatory field without an official source (or corrected by hand, which drops its source) is
// shown in the destructive colour with text and an icon, and accepting it needs an explicit tick.
// Accepting is two calls when the piece is added too: the review first, then the caller's `onDone`;
// if that second step fails the sheet is already accepted, so only that step is retried.
import { CircleAlert, ExternalLink, ShieldCheck } from 'lucide-react';
import { useState } from 'react';
import { ApiError, browserApi } from '../../lib/api.ts';
import type { FormatLocale } from '../../lib/format.ts';
import { formatDay } from '../../lib/format.ts';
import {
  buildReviewBody,
  type Edits,
  type GearModelSheet,
  reviewState,
  safeSourceUrl,
} from '../../lib/gearEnrich.ts';
import { fmt, type Messages } from '../../lib/i18n/index.ts';
import { cn } from '../../lib/utils.ts';
import { Button } from '../ui/button.tsx';
import { Input, Label } from '../ui/input.tsx';

type Gear = Messages['gear'];

export default function GearModelReview({
  model,
  gear,
  locale,
  noValue,
  withAdd,
  onDone,
  onRejected,
}: {
  model: GearModelSheet;
  gear: Gear;
  locale: FormatLocale;
  /** The catalogue's «no value» dash. */
  noValue: string;
  /** Also offer «Aceptar ficha y dar de alta»: `onDone(model, true)` creates the piece. */
  withAdd: boolean;
  /** Called after the sheet is accepted; with `add` it must create the piece (and may throw). */
  onDone: (accepted: GearModelSheet, add: boolean) => Promise<void> | void;
  /** Called after the sheet was rejected (discarded). */
  onRejected: () => void;
}) {
  const t = gear.enrich.review;
  const [edits, setEdits] = useState<Edits>({});
  const [brand, setBrand] = useState(model.brand);
  const [name, setName] = useState(model.model);
  const [ack, setAck] = useState(false);
  const [busy, setBusy] = useState<'accept' | 'add' | 'reject' | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [accepted, setAccepted] = useState<GearModelSheet | null>(null);
  const [addFailed, setAddFailed] = useState(false);

  const state = reviewState({ fields: model.fields, edits, brand, model: name, ack });
  const locked = accepted !== null;
  const label = (field: string) =>
    (t.field as Record<string, string>)[field] ?? field.replace(/_/g, ' ');
  const redLabels = state.red.map(label).join(', ');
  const origin = (t.origin as Record<string, string>)[model.origin] ?? model.origin;

  const setEdit = (field: string, value: string) =>
    setEdits((current) => ({ ...current, [field]: value }));

  async function accept(add: boolean) {
    setBusy(add ? 'add' : 'accept');
    setError(null);
    setAddFailed(false);
    let done = accepted;
    if (!done) {
      try {
        done = await browserApi().reviewGearModel(
          model.id,
          buildReviewBody({
            fields: model.fields,
            edits,
            brand,
            model: name,
            original: { brand: model.brand, model: model.model },
            ack,
          }),
        );
        setAccepted(done);
      } catch (e) {
        if (e instanceof ApiError && e.status === 409) setError(t.clash);
        else if (e instanceof ApiError && e.context.field)
          setError(`${label(e.context.field)}: ${t.invalid}`);
        else setError(t.failed);
        setBusy(null);
        return;
      }
    }
    try {
      await onDone(done, add);
    } catch {
      setAddFailed(true);
    }
    setBusy(null);
  }

  async function reject() {
    setBusy('reject');
    setError(null);
    try {
      await browserApi().rejectGearModel(model.id);
      onRejected();
    } catch {
      setError(t.rejectFailed);
      setBusy(null);
    }
  }

  return (
    <section aria-label={t.title} className="flex flex-col gap-4">
      <div>
        <h3 className="font-display text-base text-fg">{t.title}</h3>
        <p className="mt-1 text-sm text-fg-muted">{t.intro}</p>
        <p className="data-mono mt-1 text-xs text-fg-muted">
          {[
            origin,
            model.searched_at
              ? fmt(t.searchedOn, { date: formatDay(locale, model.searched_at.slice(0, 10)) })
              : '',
          ]
            .filter(Boolean)
            .join(' · ')}
        </p>
      </div>

      <div className="grid gap-3 sm:grid-cols-2">
        <div>
          <Label htmlFor={`rv-brand-${model.id}`}>{t.brand}</Label>
          <Input
            id={`rv-brand-${model.id}`}
            value={brand}
            disabled={locked}
            onChange={(e) => setBrand(e.target.value)}
          />
        </div>
        <div>
          <Label htmlFor={`rv-model-${model.id}`}>{t.model}</Label>
          <Input
            id={`rv-model-${model.id}`}
            value={name}
            disabled={locked}
            onChange={(e) => setName(e.target.value)}
          />
        </div>
      </div>

      <div className="overflow-x-auto rounded-md border border-border">
        <table className="w-full min-w-[34rem] text-left text-sm">
          <thead>
            <tr className="border-b border-border">
              <th scope="col" className="label-mono px-3 py-2 font-normal">
                {t.columns.field}
              </th>
              <th scope="col" className="label-mono px-2 py-2 font-normal">
                {t.columns.value}
              </th>
              <th scope="col" className="label-mono px-2 py-2 font-normal">
                {t.columns.source}
              </th>
              <th scope="col" className="label-mono px-2 py-2 pr-3 font-normal">
                {t.columns.confidence}
              </th>
            </tr>
          </thead>
          <tbody>
            {state.rows.map((row) => {
              const url = safeSourceUrl(row.sourceUrl);
              const inputId = `rv-${model.id}-${row.name}`;
              return (
                <tr
                  key={row.name}
                  className={cn('border-b border-border last:border-b-0', row.red && 'bg-bg/40')}
                >
                  <th scope="row" className="px-3 py-2 align-top font-normal">
                    <label
                      htmlFor={inputId}
                      className={cn('text-sm', row.red && 'text-destructive')}
                    >
                      {label(row.name)}
                    </label>
                    {row.red ? (
                      <span className="mt-0.5 flex items-center gap-1 text-xs text-destructive">
                        <CircleAlert className="size-3.5 shrink-0" aria-hidden="true" />
                        {t.unofficial}
                      </span>
                    ) : null}
                  </th>
                  <td className="px-2 py-2 align-top">
                    <Input
                      id={inputId}
                      value={row.text}
                      disabled={locked}
                      autoComplete="off"
                      aria-invalid={row.problem === 'invalid' || undefined}
                      aria-describedby={row.problem ? `${inputId}-err` : undefined}
                      className={cn(
                        'data-mono h-8 min-w-24 px-2 text-sm',
                        row.red && 'border-destructive text-destructive',
                        row.problem === 'invalid' && 'border-destructive',
                      )}
                      onChange={(e) => setEdit(row.name, e.target.value)}
                    />
                    {row.problem === 'invalid' ? (
                      <p id={`${inputId}-err`} className="mt-1 text-xs text-destructive">
                        {t.invalid}
                      </p>
                    ) : row.removed ? (
                      <p className="mt-1 text-xs text-fg-muted">{t.removeHint}</p>
                    ) : row.changed ? (
                      <p className="mt-1 text-xs text-fg-muted">{t.edited}</p>
                    ) : null}
                  </td>
                  <td className="px-2 py-2 align-top text-xs">
                    {row.changed ? (
                      <span className="text-fg-muted">{t.noSource}</span>
                    ) : url && row.host ? (
                      <span className="flex flex-col gap-1">
                        <a
                          href={url}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="inline-flex items-center gap-1 text-fg underline hover:text-accent"
                        >
                          <span className="data-mono [overflow-wrap:anywhere]">{row.host}</span>
                          <ExternalLink className="size-3 shrink-0" aria-hidden="true" />
                        </a>
                        {row.official ? (
                          <span className="inline-flex w-fit items-center gap-1 rounded-sm border border-ok px-1.5 py-0.5 text-ok">
                            <ShieldCheck className="size-3" aria-hidden="true" />
                            {t.official}
                          </span>
                        ) : (
                          <span className="text-fg-muted">{t.unofficial}</span>
                        )}
                      </span>
                    ) : (
                      <span className="text-fg-muted">{t.noSource}</span>
                    )}
                  </td>
                  <td className="data-mono px-2 py-2 pr-3 align-top text-xs text-fg-muted">
                    {row.changed ? noValue : t.confidence[row.confidence]}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      {state.needsAck && !locked ? (
        <div className="rounded-md border border-destructive p-3 text-sm">
          <p className="flex items-start gap-2 font-medium text-destructive">
            <CircleAlert className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
            {t.regulatoryTitle}
          </p>
          <p className="mt-1 text-fg-muted">{fmt(t.regulatoryBody, { list: redLabels })}</p>
          <label className="mt-3 flex cursor-pointer items-start gap-2.5 text-fg">
            <input
              type="checkbox"
              checked={ack}
              onChange={(e) => setAck(e.target.checked)}
              className="mt-0.5 size-4 shrink-0 accent-(--accent)"
            />
            <span>{t.ack}</span>
          </label>
        </div>
      ) : null}

      {model.sources.length > 0 ? (
        <details className="text-xs text-fg-muted">
          <summary className="cursor-pointer select-none">
            {t.sources} · {model.sources.length}
          </summary>
          <ul className="mt-2 flex flex-col gap-1">
            {model.sources.map((source) => {
              const url = safeSourceUrl(source.url);
              return (
                <li key={source.url} className="[overflow-wrap:anywhere]">
                  {url ? (
                    <a
                      href={url}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="underline hover:text-fg"
                    >
                      {source.title || source.url}
                    </a>
                  ) : (
                    source.title
                  )}
                </li>
              );
            })}
          </ul>
        </details>
      ) : null}

      {state.remaining === 0 ? (
        <p role="alert" className="text-sm text-warn">
          {t.noneLeft}
        </p>
      ) : state.needsAck && !ack && !locked ? (
        <p className="text-xs text-fg-muted">{t.ackNeeded}</p>
      ) : null}

      {locked ? (
        <p role="status" className="text-sm text-ok">
          {fmt(t.accepted, { name: accepted?.name ?? model.name })}
        </p>
      ) : null}
      {addFailed ? (
        <p role="alert" className="text-sm text-destructive">
          {t.addFailed}
        </p>
      ) : null}
      {error ? (
        <p role="alert" className="text-sm text-destructive">
          {error}
        </p>
      ) : null}

      <div className="flex flex-wrap justify-end gap-2">
        {locked ? (
          addFailed ? (
            <Button type="button" onClick={() => accept(true)} disabled={busy !== null}>
              {t.retryAdd}
            </Button>
          ) : null
        ) : (
          <>
            <Button type="button" variant="ghost" onClick={reject} disabled={busy !== null}>
              {busy === 'reject' ? t.discarding : t.discard}
            </Button>
            <Button
              type="button"
              variant={withAdd ? 'outline' : 'default'}
              onClick={() => accept(false)}
              disabled={busy !== null || !state.canAccept}
            >
              {busy === 'accept' ? t.accepting : t.accept}
            </Button>
            {withAdd ? (
              <Button
                type="button"
                onClick={() => accept(true)}
                disabled={busy !== null || !state.canAccept}
              >
                {busy === 'add' ? t.accepting : t.acceptAndAdd}
              </Button>
            ) : null}
          </>
        )}
      </div>
    </section>
  );
}
