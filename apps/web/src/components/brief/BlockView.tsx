// SPDX-License-Identifier: AGPL-3.0-or-later
// How one block of the brief reads, for what is written and for what the assistant proposes (E81b,
// E81c). Pure display: an empty block says «Por escribir», never a placeholder value.
import {
  type Block,
  type BriefConstraints,
  type BriefDeliverable,
  deliverableLine,
} from '../../lib/brief.ts';
import { formatDate, formatMoney } from '../../lib/format.ts';
import type { Locale, Messages } from '../../lib/i18n/index.ts';

export type BriefCopy = Pick<Messages, 'brief' | 'common' | 'errors' | 'enums' | 'quality'>;

/** What a block shows: a written brief, or the fields of a proposal laid over an empty one. */
export interface View {
  client?: string | null;
  self_initiated?: boolean;
  product?: string;
  piece_type?: string;
  due_date?: string | null;
  launch_date?: string | null;
  budget_amount?: number | null;
  budget_currency?: string | null;
  objective?: string;
  key_points?: string[];
  audience?: string;
  tone?: string;
  constraints?: Partial<BriefConstraints> | null;
  deliverables?: Partial<BriefDeliverable>[];
}

export function ToWrite({ copy }: { copy: BriefCopy }) {
  return <span className="text-fg-muted italic">{copy.brief.toWrite}</span>;
}

/** The block's value as text lines, or null when there is nothing to show. */
export function BlockView({
  block,
  v,
  copy,
  locale,
  referenceNames,
}: {
  block: Block;
  v: View;
  copy: BriefCopy;
  locale: Locale;
  referenceNames: string[];
}) {
  const t = copy.brief;
  const text = (value: string | null | undefined) =>
    value ? (
      <p className="text-sm leading-relaxed whitespace-pre-line">{value}</p>
    ) : (
      <ToWrite copy={copy} />
    );
  switch (block) {
    case 'client':
      if (v.self_initiated) {
        return (
          <div>
            <p className="text-sm font-medium">{t.kind.own}</p>
            <p className="text-fg-muted text-sm">{t.hints.client}</p>
          </div>
        );
      }
      return text(v.client);
    case 'product':
      return text(v.product);
    case 'piece_type':
      return text(v.piece_type);
    case 'objective':
      return text(v.objective);
    case 'audience':
      return text(v.audience);
    case 'tone':
      return v.tone || referenceNames.length > 0 ? (
        <div className="flex flex-col gap-2">
          {v.tone ? text(v.tone) : null}
          {referenceNames.length > 0 ? (
            <ul className="flex flex-wrap gap-1.5" aria-label={t.labels.references}>
              {referenceNames.map((name) => (
                <li
                  key={name}
                  className="border-control-border text-fg-muted rounded-full border px-2.5 py-0.5 text-xs"
                >
                  {name}
                </li>
              ))}
            </ul>
          ) : null}
        </div>
      ) : (
        <ToWrite copy={copy} />
      );
    case 'due': {
      if (!v.due_date && !v.launch_date) return <ToWrite copy={copy} />;
      const parts = [
        v.due_date ? `${t.labels.dueDate} ${formatDate(locale, v.due_date)}` : '',
        v.launch_date ? `${t.labels.launchDate} ${formatDate(locale, v.launch_date)}` : '',
      ].filter(Boolean);
      return <p className="data-mono text-sm">{parts.join(' · ')}</p>;
    }
    case 'budget':
      return v.budget_amount === null || v.budget_amount === undefined ? (
        <ToWrite copy={copy} />
      ) : (
        <p className="data-mono text-sm">
          {formatMoney(locale, v.budget_amount, v.budget_currency ?? 'EUR')}{' '}
          <span className="text-fg-muted">· {t.labels.optional}</span>
        </p>
      );
    case 'key_points': {
      const points = v.key_points ?? [];
      return points.length > 0 ? (
        <ul className="list-disc pl-5 text-sm leading-relaxed">
          {points.map((p) => (
            <li key={p}>{p}</li>
          ))}
        </ul>
      ) : (
        <ToWrite copy={copy} />
      );
    }
    case 'constraints': {
      const c = v.constraints;
      const rows: [string, string][] = [];
      if (c?.max_duration_s) rows.push([t.labels.duration, `${c.max_duration_s} s`]);
      if (c?.formats?.length) rows.push([t.labels.formats, c.formats.join(', ')]);
      if (c?.mandatory?.length) rows.push([t.labels.mandatory, c.mandatory.join(' · ')]);
      return rows.length > 0 ? (
        <dl className="grid grid-cols-[7rem_1fr] gap-x-4 gap-y-1 text-sm">
          {rows.map(([k, value]) => (
            <div key={k} className="contents">
              <dt className="text-fg-muted">{k}</dt>
              <dd>{value}</dd>
            </div>
          ))}
        </dl>
      ) : (
        <ToWrite copy={copy} />
      );
    }
    case 'deliverables': {
      const rows = v.deliverables ?? [];
      const lines = rows.map((d) => deliverableLine(d, copy.enums.orientation));
      const seen = new Map<string, number>();
      return lines.length > 0 ? (
        <ul className="flex flex-col gap-1 text-sm">
          {lines.map((line) => {
            const n = (seen.get(line) ?? 0) + 1;
            seen.set(line, n);
            return <li key={`${line}#${n}`}>{line}</li>;
          })}
        </ul>
      ) : (
        <ToWrite copy={copy} />
      );
    }
  }
}
