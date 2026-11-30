// SPDX-License-Identifier: AGPL-3.0-or-later
// E61 · «Última versión conocida» of the firmware and the AI check that fills it (ADR-031 §6 bis):
// the same budget -> explicit approval -> progress flow as the spec sheet, in `firmware` mode.
// Only a piece added from an accepted sheet has a model to check; the alert «hay firmware más
// nuevo» comes from the API, this only lays it out.
import { CircleAlert, ExternalLink, Sparkles } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import { browserApi } from '../../lib/api.ts';
import type { FormatLocale } from '../../lib/format.ts';
import { formatDay } from '../../lib/format.ts';
import type { GearAlert } from '../../lib/gear.ts';
import {
  buttonWithCost,
  type EnrichAvailability,
  type GearModelSheet,
  latestFirmware,
  safeSourceUrl,
  sourceHost,
} from '../../lib/gearEnrich.ts';
import { fmt, type Messages } from '../../lib/i18n/index.ts';
import { Button } from '../ui/button.tsx';
import EnrichBox, { reasonText } from './EnrichBox.tsx';
import { useEnrichment } from './useEnrichment.ts';

export default function GearFirmware({
  itemName,
  currentVersion,
  alerts,
  initialModel,
  canEdit,
  locale,
  gear,
  noValue,
  onChecked,
}: {
  itemName: string;
  currentVersion: string | null;
  alerts: readonly GearAlert[];
  /** The accepted sheet behind the piece (`catalog_key` = `model:<id>`), if it has one. */
  initialModel: GearModelSheet | null;
  canEdit: boolean;
  locale: FormatLocale;
  gear: Messages['gear'];
  /** The catalogue's «no value» dash. */
  noValue: string;
  /** The piece changed on the server (its alerts did): reload it. */
  onChecked: () => Promise<void> | void;
}) {
  const t = gear.enrich.firmware;
  const [model, setModel] = useState<GearModelSheet | null>(initialModel);
  const [availability, setAvailability] = useState<EnrichAvailability | null>(null);
  const [availabilityFailed, setAvailabilityFailed] = useState(false);
  const enrichment = useEnrichment('firmware');
  const phase = enrichment.phase;
  const checked = useRef(onChecked);
  checked.current = onChecked;

  const modelId = model?.id ?? null;
  const category = model?.category ?? null;
  useEffect(() => {
    if (!canEdit || modelId === null) return;
    let alive = true;
    browserApi()
      .enrichAvailability(category ?? undefined)
      .then((row) => {
        if (alive) setAvailability(row);
      })
      .catch(() => {
        if (alive) setAvailabilityFailed(true);
      });
    return () => {
      alive = false;
    };
  }, [canEdit, modelId, category]);

  // The search finished: read the stored version back and let the sheet re-read its alerts.
  const done = phase.kind === 'done';
  const reset = enrichment.reset;
  useEffect(() => {
    if (!done || modelId === null) return;
    let alive = true;
    browserApi()
      .gearModel(modelId)
      .then((row) => alive && setModel(row))
      .catch(() => undefined);
    Promise.resolve(checked.current()).catch(() => undefined);
    const timer = setTimeout(reset, 4000);
    return () => {
      alive = false;
      clearTimeout(timer);
    };
  }, [done, modelId, reset]);

  const latest = latestFirmware(model);
  const outdated = alerts.find((a) => a.kind === 'firmware_outdated');
  const url = safeSourceUrl(latest?.sourceUrl);
  const host = sourceHost(latest?.sourceUrl);
  const off = availabilityFailed || (availability !== null && !availability.available);
  const pending = availability === null && !availabilityFailed;

  // Only a piece added from an accepted sheet has a model to check; the others show nothing.
  if (!model) return null;

  return (
    <div className="flex flex-col gap-3 rounded-lg border border-border bg-surface p-4">
      <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
        <h3 className="label-mono">{t.title}</h3>
        {model ? (
          <p className="data-mono text-right text-sm">
            {latest
              ? fmt(t.value, {
                  version: latest.value,
                  date: latest.searchedAt
                    ? formatDay(locale, latest.searchedAt.slice(0, 10))
                    : noValue,
                })
              : t.none}
          </p>
        ) : null}
      </div>

      {latest && url && host ? (
        <a
          href={url}
          target="_blank"
          rel="noopener noreferrer"
          className="inline-flex w-fit items-center gap-1.5 text-xs text-fg-muted underline hover:text-fg"
        >
          {t.source}: <span className="data-mono">{host}</span>
          <ExternalLink className="size-3" aria-hidden="true" />
        </a>
      ) : null}

      {outdated ? (
        <p role="status" className="flex items-start gap-2 text-sm text-warn">
          <CircleAlert className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
          {fmt(t.newer, {
            latest: outdated.params.latest ?? latest?.value ?? '',
            current: outdated.params.current ?? currentVersion ?? '',
          })}
        </p>
      ) : latest && currentVersion ? (
        <p className="text-xs text-fg-muted">{t.upToDate}</p>
      ) : latest ? (
        <p className="text-xs text-fg-muted">{t.unknownCurrent}</p>
      ) : null}

      {canEdit && model ? (
        phase.kind === 'idle' ? (
          <div className="flex flex-col gap-1.5">
            <Button
              type="button"
              variant="outline"
              className="self-start"
              disabled={off || pending}
              onClick={() =>
                enrichment.start({ query: itemName, mode: 'firmware', model_id: model.id })
              }
            >
              <Sparkles aria-hidden="true" />
              {buttonWithCost(t.check, t.checkPlain, locale, availability?.estimate)}
            </Button>
            {off ? (
              <p className="text-xs text-fg-muted">
                {reasonText(
                  gear.enrich,
                  availabilityFailed ? null : (availability?.reason ?? null),
                )}
              </p>
            ) : null}
          </div>
        ) : (
          <EnrichBox
            phase={phase}
            mode="firmware"
            copy={gear.enrich}
            locale={locale}
            noValue={noValue}
            query={itemName}
            pollFailed={enrichment.pollFailed}
            approveFailed={enrichment.approveFailed}
            elapsedS={enrichment.elapsedS}
            onApprove={enrichment.approve}
            onDiscard={enrichment.discard}
            onReset={enrichment.reset}
          />
        )
      ) : null}
    </div>
  );
}
