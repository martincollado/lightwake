// SPDX-License-Identifier: AGPL-3.0-or-later
// E17 · Animatic for DaVinci: prepare the package, the command for the local runner, and the
// runner's state read only from its last report (steps 0-9 and the mix report). Polls while a
// report is pending. The runner is never shown as connected without a report timestamp.
import { CircleCheck, CircleDashed, CircleX, Loader, Package, TriangleAlert } from 'lucide-react';
import { useCallback, useEffect, useState } from 'react';
import { browserApi } from '../../lib/api.ts';
import {
  createPackage,
  formatAgo,
  listPackages,
  minutesSince,
  type PackageRow,
  type RunnerState,
  runnerState,
  type StepState,
  shouldPollPackage,
  stepViews,
} from '../../lib/exports.ts';
import { formatDateTime, formatNumber } from '../../lib/format.ts';
import { fmt, type Locale, type Messages, plural } from '../../lib/i18n/index.ts';
import { Button } from '../ui/button.tsx';
import RunnerConnect from './RunnerConnect.tsx';

export type AnimaticCopy = Pick<Messages, 'exportScreens' | 'common'>;

const POLL_MS = 5000;

const STATE_TONE: Record<RunnerState, string> = {
  none: 'text-fg-muted',
  waiting: 'text-fg-muted',
  dryrun: 'text-warn',
  running: 'text-info',
  done: 'text-ok',
  failed: 'text-destructive',
};

const STEP_TONE: Record<StepState, string> = {
  done: 'text-ok',
  running: 'text-info',
  planned: 'text-fg-muted',
  failed: 'text-destructive',
  pending: 'text-fg-muted',
};

function StepIcon({ state }: { state: StepState }) {
  const cls = `size-4 shrink-0 ${STEP_TONE[state]}`;
  if (state === 'done') return <CircleCheck className={cls} aria-hidden="true" />;
  if (state === 'failed') return <CircleX className={cls} aria-hidden="true" />;
  if (state === 'running') return <Loader className={`${cls} animate-spin`} aria-hidden="true" />;
  return <CircleDashed className={cls} aria-hidden="true" />;
}

export default function AnimaticPanel({
  slug,
  locale,
  initialPackages,
  disabled = false,
  noTimedShots = false,
  copy,
}: {
  slug: string;
  locale: Locale;
  initialPackages: PackageRow[];
  disabled?: boolean;
  /** No shot has a start and an end yet: the server would refuse a package, so say so first. */
  noTimedShots?: boolean;
  copy: AnimaticCopy;
}) {
  const t = copy.exportScreens;
  const [packages, setPackages] = useState(initialPackages);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [now, setNow] = useState(() => new Date());

  const latest = packages[0] ?? null;
  const state = runnerState(latest);

  const refresh = useCallback(async () => {
    try {
      setPackages(await listPackages(browserApi(), slug));
      setNow(new Date());
    } catch {
      setMessage(t.refreshFailed);
    }
  }, [slug, t.refreshFailed]);

  const polling = shouldPollPackage(latest);
  useEffect(() => {
    if (!polling) return;
    const timer = setInterval(() => {
      if (!document.hidden) void refresh();
    }, POLL_MS);
    return () => clearInterval(timer);
  }, [polling, refresh]);

  async function prepare() {
    setBusy(true);
    setMessage(null);
    try {
      await createPackage(browserApi(), slug);
      await refresh();
    } catch {
      setMessage(t.prepareFailed);
    } finally {
      setBusy(false);
    }
  }

  const minutes = minutesSince(latest?.reported_at, now);
  const stateLabel: Record<RunnerState, [string, string]> = {
    none: [t.stateNone, t.stateNoneBody],
    waiting: [t.stateWaiting, t.stateWaitingBody],
    dryrun: [t.stateDryrun, t.stateDryrunBody],
    running: [t.stateRunning, t.stateRunningBody],
    done: [t.stateDone, t.stateDoneBody],
    failed: [t.stateFailed, t.stateFailedBody],
  };
  const stepLabel: Record<StepState, string> = {
    done: t.stepDone,
    running: t.stepRunning,
    planned: t.stepPlanned,
    failed: t.stepFailed,
    pending: t.stepPending,
  };
  const report = latest?.report ?? null;
  const mix = report?.voice_vs_bed ?? [];
  const num = (value: number) => formatNumber(locale, value, 1);

  return (
    <div className="grid gap-4 @3xl:grid-cols-2">
      <section className="border-border bg-surface flex flex-col gap-4 rounded-lg border p-5">
        <h2 className="font-display text-xl">{t.packageTitle}</h2>
        <p className="text-fg-muted text-sm">{t.animaticIntro}</p>
        <div className="flex flex-col items-start gap-2">
          <Button onClick={prepare} disabled={disabled || busy || noTimedShots}>
            {busy ? (
              <Loader className="animate-spin" aria-hidden="true" />
            ) : (
              <Package aria-hidden="true" />
            )}
            {busy ? t.preparing : t.prepare}
          </Button>
          <p aria-live="polite" className="text-destructive text-sm">
            {message}
          </p>
        </div>

        {latest ? (
          <div className="border-border rounded-md border p-3 text-sm">
            <p className="font-medium">
              {latest.version ? fmt(t.packageVersion, { n: latest.version }) : t.packageTitle}
              <span className="text-fg-muted font-normal">
                {' · '}
                {fmt(t.packageCreated, { date: formatDateTime(locale, latest.created_at) })}
              </span>
            </p>
            <ul className="text-fg-muted mt-1.5 flex flex-wrap gap-x-4 gap-y-1">
              <li>{plural(locale, t.countShots, latest.counts.shots)}</li>
              <li>{plural(locale, t.countVoice, latest.counts.voice_blocks)}</li>
              <li>{plural(locale, t.countCues, latest.counts.cues)}</li>
              <li>{plural(locale, t.countMusic, latest.counts.music_segments)}</li>
              <li>{plural(locale, t.countStock, latest.counts.stock_uses)}</li>
            </ul>
          </div>
        ) : (
          <p className="text-fg-muted text-sm">{noTimedShots ? t.packageNoShots : t.packageNone}</p>
        )}

        {latest ? (
          <div>
            <h3 className="label-mono pb-1.5">{t.commandTitle}</h3>
            <RunnerConnect
              action={{ kind: 'resolve', packageId: latest.package_id }}
              locale={locale}
            />
            <p className="text-fg-muted mt-2 text-xs">{t.commandNote}</p>
          </div>
        ) : null}
      </section>

      <section className="border-border bg-surface flex flex-col gap-4 rounded-lg border p-5">
        <h2 className="font-display text-xl">{t.runnerTitle}</h2>
        <div role="status" className="border-border rounded-md border p-3">
          <p className={`flex items-center gap-2 text-sm font-medium ${STATE_TONE[state]}`}>
            {state === 'failed' ? (
              <TriangleAlert className="size-4" aria-hidden="true" />
            ) : state === 'done' ? (
              <CircleCheck className="size-4" aria-hidden="true" />
            ) : state === 'running' ? (
              <Loader className="size-4 animate-spin" aria-hidden="true" />
            ) : (
              <CircleDashed className="size-4" aria-hidden="true" />
            )}
            {stateLabel[state][0]}
          </p>
          <p className="text-fg-muted mt-1 text-sm">{stateLabel[state][1]}</p>
          <p className="mt-2 text-sm">
            {minutes === null ? t.noReport : fmt(t.lastReport, { ago: formatAgo(locale, minutes) })}
          </p>
          <p className="text-fg-muted mt-1 text-xs">
            {t.ssd}: {t.ssdUnknown}
          </p>
        </div>

        <div>
          <h3 className="label-mono pb-1.5">{t.stepsTitle}</h3>
          <ol className="divide-border divide-y">
            {stepViews(report).map((step) => (
              <li key={step.id} className="flex flex-wrap items-center gap-x-3 gap-y-0.5 py-1.5">
                <StepIcon state={step.state} />
                <span className="text-fg-muted w-6 font-mono text-xs">{step.id}</span>
                <span className="min-w-0 flex-1 text-sm">{t.stepNames[step.id]}</span>
                <span className={`text-xs ${STEP_TONE[step.state]}`}>
                  {stepLabel[step.state]}
                  {step.actions !== null ? ` · ${plural(locale, t.stepActions, step.actions)}` : ''}
                </span>
                {step.message ? (
                  <span className="text-destructive basis-full pl-10 text-xs">{step.message}</span>
                ) : null}
              </li>
            ))}
          </ol>
        </div>
      </section>

      <section className="border-border bg-surface rounded-lg border p-5 @3xl:col-span-2">
        <h2 className="font-display text-xl">{t.mixTitle}</h2>
        {mix.length === 0 ? (
          <p className="text-fg-muted mt-2 text-sm">{t.mixEmpty}</p>
        ) : (
          <div className="mt-3 overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="text-fg-muted text-xs">
                <tr>
                  <th className="py-1 pr-4 font-normal">{t.mixBlock}</th>
                  <th className="py-1 pr-4 text-right font-normal">{t.mixVoice}</th>
                  <th className="py-1 pr-4 text-right font-normal">{t.mixBed}</th>
                  <th className="py-1 text-right font-normal">{t.mixDiff}</th>
                </tr>
              </thead>
              <tbody className="divide-border divide-y">
                {mix.map((row) => (
                  <tr key={row.block}>
                    <td className="py-1.5 pr-4">{row.block}</td>
                    <td className="py-1.5 pr-4 text-right tabular-nums">{num(row.voice_lufs)}</td>
                    <td className="py-1.5 pr-4 text-right tabular-nums">{num(row.bed_lufs)}</td>
                    <td className="py-1.5 text-right tabular-nums">
                      {num(row.voice_minus_bed_db)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {report?.warnings && report.warnings.length > 0 ? (
          <div className="mt-4">
            <h3 className="label-mono text-warn pb-1.5">{t.warningsTitle}</h3>
            <ul className="text-sm">
              {report.warnings.map((warning) => (
                <li key={warning} className="flex items-start gap-2 py-0.5">
                  <TriangleAlert className="text-warn mt-0.5 size-4 shrink-0" aria-hidden="true" />
                  {warning}
                </li>
              ))}
            </ul>
          </div>
        ) : null}
      </section>
    </div>
  );
}
