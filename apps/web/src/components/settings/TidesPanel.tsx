// SPDX-License-Identifier: AGPL-3.0-or-later
// E90i · Tides: where the numbers come from and how a shot shows them. Read-only (the source is
// the instance's); the two small cards on the side are examples, labelled as such.

import type { Messages } from '../../lib/i18n/index.ts';
import { StatusBadge } from '../StatusBadge.tsx';
import { Panel } from './Panel.tsx';

type Tides = Messages['settings']['tides'];

export function TidesPanel({
  on,
  source,
  copy: t,
}: {
  on: boolean;
  source: string | null;
  copy: Tides;
}) {
  return (
    <Panel
      title={t.sourceTitle}
      aside={<StatusBadge tone={on ? 'ok' : 'neutral'}>{on ? t.stateOn : t.stateOff}</StatusBadge>}
    >
      <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-8 gap-y-2.5 text-sm">
        <dt className="text-fg-muted">{t.source}</dt>
        <dd>{on ? t.sourceIhm : (source ?? t.stateOff)}</dd>
        <dt className="text-fg-muted">{t.portLabel}</dt>
        <dd>{t.portValue}</dd>
        <dt className="text-fg-muted">{t.dataLabel}</dt>
        <dd>{t.dataValue}</dd>
      </dl>
      <p className="text-fg-muted mt-4 text-[0.8125rem] leading-snug">
        {on ? t.onlySource : t.offNote}
      </p>
    </Panel>
  );
}

export function TidesExamples({ copy: t }: { copy: Tides }) {
  return (
    <Panel title={t.howTitle} aside={<span className="text-fg-muted text-xs">{t.example}</span>}>
      <ul className="flex flex-col gap-3">
        <li className="border-border rounded-md border p-3">
          <p className="data-mono text-sm">{t.exampleOkWhat}</p>
          <StatusBadge tone="ok" glyph="circle-check" className="mt-2">
            {t.exampleOkBadge}
          </StatusBadge>
        </li>
        <li className="border-border rounded-md border p-3">
          <p className="data-mono text-fg-muted text-sm">{t.exampleNoWhat}</p>
          <StatusBadge tone="warn" glyph="circle-alert" className="mt-2">
            {t.exampleNoBadge}
          </StatusBadge>
        </li>
      </ul>
    </Panel>
  );
}
