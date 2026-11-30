// SPDX-License-Identifier: AGPL-3.0-or-later
// «Calidad y trazas» and «Instrucciones gestionadas» of Ajustes, Asistente (Pen E92g, E92h, M92e).
// Read only: the instance decides whether it traces and who serves the instructions, so there is
// never a switch. Everyone sees the state and the thumbs of the last days; «Abrir Lens» and the
// managed instructions are the owner's, and the API sends them to nobody else.
import { Check, ExternalLink, ThumbsDown, ThumbsUp, TriangleAlert } from 'lucide-react';
import { useState } from 'react';
import { fmt, type Messages } from '../../lib/i18n/index.ts';
import { cn } from '../../lib/utils.ts';
import { createAssistantClient } from '../assistant/assistantClient.ts';
import { safeUrl } from '../assistant/details.ts';
import { figuresOf, type Quality } from '../assistant/quality.ts';
import { Panel } from './Panel.tsx';

type Copy = Messages['quality']['settings'];

function Badge({ tone, children }: { tone: 'ok' | 'muted'; children: string }) {
  return (
    <span
      className={cn(
        'inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[0.6875rem]',
        tone === 'ok' ? 'border-ok text-ok' : 'border-control-border text-fg-muted',
      )}
    >
      {tone === 'ok' ? <Check aria-hidden="true" className="size-3" /> : null}
      {children}
    </span>
  );
}

function Figure({ label, value, icon }: { label: string; value: number; icon: 'up' | 'down' }) {
  const Icon = icon === 'up' ? ThumbsUp : ThumbsDown;
  return (
    <div className="border-border flex-1 rounded-md border p-3">
      <p className="text-fg-muted m-0 flex items-center gap-1.5 text-xs">
        <Icon aria-hidden="true" className="size-3.5" />
        {label}
      </p>
      <p className="data-mono font-display m-0 mt-1 text-2xl">{value}</p>
    </div>
  );
}

export function QualityCard({ initial, copy }: { initial: Quality | null; copy: Copy }) {
  const [quality, setQuality] = useState<Quality | null>(initial);
  const [failed, setFailed] = useState(initial === null);
  const [busy, setBusy] = useState(false);

  const retry = async () => {
    setBusy(true);
    const next = await createAssistantClient().quality();
    setBusy(false);
    setQuality(next);
    setFailed(next === null);
  };

  if (failed || quality === null) {
    return (
      <Panel title={copy.title}>
        <p role="alert" className="text-destructive m-0 flex items-center gap-2 text-sm">
          <TriangleAlert aria-hidden="true" className="size-4 shrink-0" />
          {copy.failed}
        </p>
        <button
          type="button"
          onClick={() => void retry()}
          disabled={busy}
          className="border-control-border hover:bg-surface-2 focus-visible:ring-accent mt-3 inline-flex h-8 items-center rounded-md border px-3 text-[0.8125rem] font-medium focus-visible:ring-2 focus-visible:outline-none disabled:opacity-50"
        >
          {copy.retry}
        </button>
      </Panel>
    );
  }

  const figures = figuresOf(quality);
  const lens = safeUrl(quality.lensUrl ?? null);
  return (
    <Panel title={copy.title}>
      <div className="flex items-center justify-between gap-2">
        <p className="m-0 text-sm font-medium">{copy.traces}</p>
        <Badge tone={quality.traces ? 'ok' : 'muted'}>
          {quality.traces ? copy.tracesOn : copy.tracesOff}
        </Badge>
      </div>
      <p className="text-fg-muted mt-1 text-[0.8125rem] leading-snug">
        {quality.traces ? copy.tracesOnBody : copy.tracesOffBody}
      </p>
      <p className="data-mono text-fg-muted mt-4 mb-2 text-[0.625rem] uppercase tracking-[1.5px]">
        {fmt(copy.week, { n: quality.days })}
      </p>
      {figures.kind === 'some' ? (
        <>
          <div className="flex gap-2">
            <Figure label={copy.useful} value={figures.up} icon="up" />
            <Figure label={copy.notUseful} value={figures.down} icon="down" />
          </div>
          <p className="text-fg-muted mt-2 text-[0.8125rem] leading-snug">
            {fmt(copy.summary, {
              pct: figures.usefulPct,
              rated: figures.rated,
              answers: figures.answers,
            })}
          </p>
        </>
      ) : (
        <p className="text-fg-muted m-0 text-[0.8125rem] leading-snug">
          {figures.kind === 'off' ? copy.noData : copy.none}
        </p>
      )}
      {quality.lensUrl !== undefined ? (
        <div className="mt-4 space-y-2">
          {lens ? (
            <a
              href={lens}
              target="_blank"
              rel="noopener noreferrer"
              className="border-control-border hover:bg-surface-2 focus-visible:ring-accent flex h-9 items-center justify-center gap-2 rounded-md border text-sm font-medium focus-visible:ring-2 focus-visible:outline-none"
            >
              <ExternalLink aria-hidden="true" className="size-4" />
              {copy.openLens}
            </a>
          ) : (
            <p className="text-fg-muted m-0 text-[0.8125rem] leading-snug">{copy.noLens}</p>
          )}
          <p className="text-fg-muted m-0 text-[0.6875rem]">{copy.ownerNote}</p>
        </div>
      ) : null}
    </Panel>
  );
}

/** The owner's row: who serves the instructions of each specialist. */
export function ManagedInstructions({
  source,
  specialists,
  names,
  copy,
}: {
  source: 'litellm' | 'lightwake';
  specialists: string[];
  names: Record<string, string>;
  copy: Copy['instructions'];
}) {
  const managed = source === 'litellm';
  return (
    <Panel
      title={copy.title}
      aside={<Badge tone="muted">{managed ? copy.litellm : copy.lightwake}</Badge>}
    >
      <p className="text-fg-muted m-0 text-[0.8125rem] leading-snug">
        {managed ? copy.litellmBody : copy.lightwakeBody}
      </p>
      {managed && specialists.length > 0 ? (
        <ul className="m-0 mt-3 flex list-none flex-wrap gap-1.5 p-0">
          {specialists.map((id) => (
            <li
              key={id}
              className="border-control-border text-fg-muted rounded-full border px-2.5 py-0.5 text-[0.75rem]"
            >
              {names[id] ?? id}
            </li>
          ))}
        </ul>
      ) : null}
    </Panel>
  );
}
