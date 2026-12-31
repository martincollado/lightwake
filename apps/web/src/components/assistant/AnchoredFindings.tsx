// SPDX-License-Identifier: AGPL-3.0-or-later
// Findings anchored to the thing they talk about (DESIGN §6b): a pill with glyph and label
// (`▲ AVISO` in warn, `◇ NOTA` muted) and, on hover or focus, a card with title, figure and source.
// Two ways to use it:
//  - `<AnchorPill entity="shot:1.3" copy />` inline, inside a React component that owns the row
//    (the shots table). It never portals into DOM another React root owns.
//  - `<AnchoredFindings kind="location" copy />` as a small island in an Astro page: it finds the
//    elements carrying `data-entity="kind:value"`, and portals a pill into the empty element
//    marked `data-anchor-slot` inside each one that has findings.
// Not painted when the assistant is off. With `no_key` or `cap` it is: the figures are
// deterministic. If two findings share an entity the second folds into the first as `+1`.
import { type ReactNode, useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { fmt, type Locale, type Messages } from '../../lib/i18n/index.ts';
import { cn } from '../../lib/utils.ts';
import { entityHosts, findingsForEntity } from './anchors.ts';
import { type Finding, formatFigure } from './assistantModel.ts';
import { assistant } from './assistantStore.ts';
import { useAssistant } from './useAssistant.ts';

type Copy = Messages['assistant'];

/** Findings for one entity key, or none while the assistant is off or loading. */
export function useEntityFindings(key: string): Finding[] {
  const state = useAssistant();
  if (!state.status || state.status.status === 'off') return [];
  return findingsForEntity(state.findings, key);
}

const CARD_WIDTH = 256;

/**
 * Fixed to the viewport next to the pill so no `overflow` wrapper (the shots table scrolls
 * sideways) can clip it; clamped so it never leaves the screen on either side.
 */
function PillCard({
  findings,
  copy,
  locale,
  anchor,
}: {
  findings: Finding[];
  copy: Copy;
  locale: Locale;
  anchor: DOMRect;
}) {
  const left = Math.max(8, Math.min(anchor.left, window.innerWidth - CARD_WIDTH - 8));
  const flip = anchor.bottom + 160 > window.innerHeight;
  return (
    <div
      role="tooltip"
      style={{
        position: 'fixed',
        left,
        width: CARD_WIDTH,
        ...(flip ? { bottom: window.innerHeight - anchor.top + 4 } : { top: anchor.bottom + 4 }),
      }}
      className="border-border bg-surface-2 z-50 space-y-2 rounded-md border p-3 text-left shadow-lg"
    >
      {findings.map((finding) => (
        <div key={finding.id}>
          <p className="m-0 text-sm font-medium [overflow-wrap:anywhere]">{finding.title}</p>
          {finding.figure ? (
            <p className="text-fg-muted m-0 text-xs [overflow-wrap:anywhere]">
              {formatFigure(finding.figure, locale, copy.units)}
            </p>
          ) : null}
          <p className="data-mono text-fg-muted m-0 mt-0.5 text-[0.625rem] uppercase [overflow-wrap:anywhere]">
            {fmt(copy.panel.source, { source: finding.source })}
          </p>
        </div>
      ))}
    </div>
  );
}

export function AnchorPill({
  entity,
  copy,
  className,
}: {
  /** `kind:value`, the same string as the host's `data-entity`. */
  entity: string;
  copy: Copy;
  className?: string;
}) {
  const findings = useEntityFindings(entity);
  const { locale } = useAssistant();
  const [anchor, setAnchor] = useState<DOMRect | null>(null);
  const wrapper = useRef<HTMLSpanElement>(null);
  const show = () => setAnchor(wrapper.current?.getBoundingClientRect() ?? null);
  const hide = () => setAnchor(null);
  const first = findings[0];
  if (!first) return null;
  const warning = first.severity === 'warning';
  const label = warning ? copy.anchored.warning : copy.anchored.note;
  return (
    // biome-ignore lint/a11y/noStaticElementInteractions: hover only reveals the card; the button inside is the control (focus also reveals it)
    <span
      ref={wrapper}
      className={cn('inline-flex', className)}
      onMouseEnter={show}
      onMouseLeave={hide}
    >
      <button
        type="button"
        data-testid="anchored-finding"
        aria-label={fmt(copy.anchored.open, { title: first.title })}
        onFocus={show}
        onBlur={hide}
        onClick={() => assistant.focusFinding(first.id)}
        // On touch the button grows to its 44 px target; only the mark inside it is painted, and the
        // extra height does not push the row apart.
        className="inline-flex items-center rounded-sm pointer-coarse:-my-2.5"
      >
        <span
          className={cn(
            'data-mono bg-surface inline-flex items-center gap-1 rounded-sm border px-1.5 py-0.5 text-[0.625rem] uppercase tracking-[1.5px] whitespace-nowrap',
            warning ? 'border-warn text-warn' : 'border-control-border text-fg-muted',
          )}
        >
          <span aria-hidden="true">{warning ? '▲' : '◇'}</span>
          {label}
          {findings.length > 1 ? (
            <span className="normal-case">
              {fmt(copy.anchored.more, { n: findings.length - 1 })}
            </span>
          ) : null}
        </span>
      </button>
      {anchor ? <PillCard findings={findings} copy={copy} locale={locale} anchor={anchor} /> : null}
    </span>
  );
}

/** Island for Astro pages: pills portalled into the `data-anchor-slot` of each `data-entity` host. */
export default function AnchoredFindings({ kind, copy }: { kind: string; copy: Copy }): ReactNode {
  const state = useAssistant();
  const [slots, setSlots] = useState<[string, Element][]>([]);

  // Hosts are server-rendered, so they exist by the time this island hydrates.
  useEffect(() => {
    const found: [string, Element][] = [];
    for (const [key, host] of entityHosts(document, kind)) {
      const slot = host.querySelector('[data-anchor-slot]');
      if (slot) found.push([key, slot]);
    }
    setSlots(found);
  }, [kind]);

  if (!state.status || state.status.status === 'off') return null;
  return slots.map(([key, slot]) =>
    createPortal(<AnchorPill entity={key} copy={copy} />, slot, key),
  );
}
