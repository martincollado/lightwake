// SPDX-License-Identifier: AGPL-3.0-or-later
// E51 · Control room: devices, input level, background noise and latency calibration. The same
// pieces, smaller, are the right column of the reader (`CompactControl`). Latency is measured by
// cross-correlation (loopback) or by clapping to four clicks, and kept per browser and device.
import {
  Activity,
  CircleCheck,
  Headphones,
  ListChecks,
  Mic,
  OctagonAlert,
  RotateCcw,
  Timer,
  TriangleAlert,
  Volume1,
  Waves,
  X,
} from 'lucide-react';
import { useState } from 'react';
import { formatDateTime, formatNumber } from '../../lib/format.ts';
import { fmt, type Locale } from '../../lib/i18n/index.ts';
import {
  clapLatency,
  classify,
  framesAt,
  lagByCorrelation,
  noiseFloorDb,
} from '../../lib/studio/index.ts';
import type { StudioView } from '../../lib/studio-api.ts';
import {
  detectOnsets,
  type LatencyMethod,
  latencyFor,
  makeBurst,
  median,
  meterFraction,
  referenceSignal,
  type StudioPrefs,
  toMs,
  withLatency,
} from '../../lib/studio-prefs.ts';
import { cn } from '../../lib/utils.ts';
import { Button } from '../ui/button.tsx';
import { Select } from '../ui/input.tsx';
import { LevelBar, StudioHeader, StudioTabs, studioHref } from './StudioParts.tsx';
import {
  decodeMono,
  type Microphone,
  type StudioCopy,
  useMicrophone,
  usePrefs,
} from './StudioState.ts';

const sleep = (ms: number) => new Promise<void>((resolve) => setTimeout(resolve, ms));

function Card({
  icon: Icon,
  title,
  children,
  aside,
}: {
  icon: typeof Mic;
  title: string;
  children: React.ReactNode;
  aside?: React.ReactNode;
}) {
  return (
    <section className="border-border bg-surface rounded-lg border p-5">
      <header className="mb-4 flex items-center justify-between gap-3">
        <h2 className="flex items-center gap-2 text-[0.9375rem]">
          <Icon className="size-4" aria-hidden="true" />
          {title}
        </h2>
        {aside}
      </header>
      {children}
    </section>
  );
}

function DeviceSelect({
  id,
  label,
  value,
  devices,
  onChange,
  fallback,
  icon: Icon,
}: {
  id: string;
  label: string;
  value: string | null;
  devices: MediaDeviceInfo[];
  onChange: (id: string | null) => void;
  fallback: string;
  icon?: typeof Mic;
}) {
  return (
    <div className="border-control-border bg-bg flex items-center gap-3 rounded-md border px-3 py-2">
      {Icon ? <Icon className="text-fg-muted size-4 shrink-0" aria-hidden="true" /> : null}
      <div className="min-w-0 flex-1">
        <label htmlFor={id} className="label-mono block">
          {label}
        </label>
        <Select
          id={id}
          value={value ?? ''}
          onChange={(e) => onChange(e.target.value || null)}
          className="h-8 border-0 px-0"
        >
          <option value="">{fallback}</option>
          {devices.map((d, i) => (
            <option key={d.deviceId || i} value={d.deviceId}>
              {d.label || `${fallback} ${i + 1}`}
            </option>
          ))}
        </Select>
      </div>
    </div>
  );
}

/** Level verdict, always icon plus text (never colour alone). */
export function LevelVerdict({
  mic,
  copy,
  locale,
}: {
  mic: Microphone;
  copy: StudioCopy;
  locale: Locale;
}) {
  const t = copy.studio.level;
  const { meter } = mic;
  if (mic.state !== 'ready') return <p className="text-fg-muted text-sm">{t.idle}</p>;
  const kind = meter.clipped ? 'clip' : classify({ peakDb: meter.holdDb, rmsDb: meter.rmsDb });
  const peak = formatNumber(locale, meter.maxPeakDb > -120 ? meter.maxPeakDb : meter.holdDb, 1);
  if (kind === 'clip') {
    return (
      <p className="text-destructive flex items-center gap-2 text-sm">
        <OctagonAlert className="size-4" aria-hidden="true" />
        {t.clip}
      </p>
    );
  }
  if (kind === 'high') {
    return (
      <p className="text-warn flex items-center gap-2 text-sm">
        <TriangleAlert className="size-4" aria-hidden="true" />
        {t.high}
      </p>
    );
  }
  if (kind === 'low') {
    return (
      <p className="text-warn flex items-center gap-2 text-sm">
        <Volume1 className="size-4" aria-hidden="true" />
        {t.low}
      </p>
    );
  }
  return (
    <p className="text-fg-muted flex items-center gap-2 text-sm">
      <CircleCheck className="size-4" aria-hidden="true" />
      {fmt(t.good, { peak })}
    </p>
  );
}

function Checklist({
  mic,
  prefs,
  copy,
  locale,
}: {
  mic: Microphone;
  prefs: StudioPrefs;
  copy: StudioCopy;
  locale: Locale;
}) {
  const t = copy.studio.checks;
  const latency = latencyFor(prefs, prefs.micId, prefs.sinkId);
  const processingOff =
    mic.state === 'ready' &&
    mic.checks
      .filter((c) => ['echoCancellation', 'noiseSuppression', 'autoGainControl'].includes(c.id))
      .every((c) => c.ok);
  const rate = mic.settings?.sampleRate;
  const items: { ok: boolean | null; text: string }[] = [
    { ok: mic.state === 'ready', text: mic.state === 'ready' ? t.permission : t.noPermission },
    {
      ok: mic.state === 'ready' ? processingOff : null,
      text: processingOff ? t.processingOff : t.processingOn,
    },
    {
      ok: mic.state === 'ready' ? rate === 48000 : null,
      text: rate
        ? fmt(rate === 48000 ? t.format : t.formatOther, {
            khz: formatNumber(locale, rate / 1000, 1),
          })
        : t.formatUnknown,
    },
    {
      ok: latency !== null,
      text: latency
        ? fmt(t.latencyDone, {
            ms: toMs(latency.seconds),
            method: copy.studio.latency[latency.method],
          })
        : t.latencyEstimated,
    },
    {
      ok: prefs.sinkId !== null,
      text: prefs.sinkId !== null ? t.outputHeadphones : t.outputSystem,
    },
    { ok: mic.meter.clipped ? false : null, text: mic.meter.clipped ? t.clipped : t.noClip },
  ];
  return (
    <ul className="space-y-2 text-sm">
      {items.map((item) => (
        <li key={item.text} className="flex items-center gap-3">
          {item.ok === true ? (
            <CircleCheck className="text-ok size-4 shrink-0" aria-hidden="true" />
          ) : item.ok === false ? (
            <OctagonAlert className="text-destructive size-4 shrink-0" aria-hidden="true" />
          ) : (
            <Headphones className="text-fg-muted size-4 shrink-0" aria-hidden="true" />
          )}
          <span>{item.text}</span>
        </li>
      ))}
    </ul>
  );
}

// ── Calibration ─────────────────────────────────────────────────────────────────

type Busy = null | 'noise' | 'latency';

function useCalibration(
  mic: Microphone,
  prefs: StudioPrefs,
  update: (p: Partial<StudioPrefs>) => void,
) {
  const [busy, setBusy] = useState<Busy>(null);
  const [error, setError] = useState<'mic' | 'failed' | 'few' | null>(null);
  const [countdown, setCountdown] = useState<number | null>(null);

  async function measureNoise(seconds = 5) {
    const opened = await mic.open();
    const { ctx, recorder } = mic.current();
    if (!opened || !recorder || !ctx) return setError('mic');
    setBusy('noise');
    setError(null);
    try {
      recorder.start();
      for (let s = seconds; s > 0; s--) {
        setCountdown(s);
        await sleep(1000);
      }
      setCountdown(null);
      const result = await recorder.stop();
      const { samples } = await decodeMono(ctx, result.wav);
      update({ noise: { db: noiseFloorDb(samples), at: new Date().toISOString() } });
    } catch {
      setError('failed');
    } finally {
      setCountdown(null);
      setBusy(null);
    }
  }

  function click(ctx: AudioContext, at: number) {
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    osc.frequency.value = 1000;
    gain.gain.value = 10 ** (-18 / 20);
    osc.connect(gain).connect(ctx.destination);
    osc.start(at);
    osc.stop(at + 0.02);
  }

  async function testLatency(method: LatencyMethod) {
    const opened = await mic.open();
    const { ctx, recorder } = mic.current();
    if (!opened || !recorder || !ctx) return setError('mic');
    setBusy('latency');
    setError(null);
    const readings: number[] = [];
    try {
      if (method === 'clap') {
        const first = ctx.currentTime + 1;
        const clicks = [0, 1, 2, 3].map((i) => first + i);
        recorder.start();
        for (const at of clicks) click(ctx, at);
        await sleep(5500);
        const result = await recorder.stop();
        const { samples, sampleRate } = await decodeMono(ctx, result.wav);
        const onsets = detectOnsets(samples, sampleRate, { thresholdDb: -30, minGapS: 0.4 });
        const pairsClick: number[] = [];
        const pairsClap: number[] = [];
        for (const at of clicks) {
          const rel = at - result.startContextTime;
          const hit = onsets.find((o) => o >= rel - 0.05 && o <= rel + 0.5);
          if (hit !== undefined) {
            pairsClick.push(rel);
            pairsClap.push(hit);
            readings.push(hit - rel);
          }
        }
        if (pairsClick.length < 2) return setError('few');
        const seconds = clapLatency(pairsClick, pairsClap);
        store(seconds, 'clap', readings);
      } else {
        const burst = makeBurst(ctx.sampleRate);
        for (let i = 0; i < 3; i++) {
          recorder.start();
          const buffer = ctx.createBuffer(1, burst.length, ctx.sampleRate);
          buffer.copyToChannel(burst, 0);
          const source = ctx.createBufferSource();
          source.buffer = buffer;
          source.connect(ctx.destination);
          const playAt = ctx.currentTime + 0.4;
          source.start(playAt);
          await sleep(1800);
          const result = await recorder.stop();
          const { samples, sampleRate } = await decodeMono(ctx, result.wav);
          const expectedAt = playAt - result.startContextTime;
          const reference = referenceSignal(
            burst,
            sampleRate,
            expectedAt + burst.length / sampleRate + 0.01,
            expectedAt,
          );
          const lag = lagByCorrelation(reference, samples, sampleRate, 0.5);
          if (Number.isFinite(lag)) readings.push(lag);
        }
        if (readings.length < 2) return setError('few');
        store(median(readings), 'loopback', readings);
      }
    } catch {
      setError('failed');
    } finally {
      setBusy(null);
    }
  }

  function store(seconds: number, method: LatencyMethod, samples: number[]) {
    const next = withLatency(prefs, prefs.micId, prefs.sinkId, {
      seconds,
      method,
      at: new Date().toISOString(),
      samples,
    });
    update({ latency: next.latency });
  }

  return { busy, error, countdown, measureNoise, testLatency };
}

// ── Screen ──────────────────────────────────────────────────────────────────────

function MicCard({
  mic,
  prefs,
  update,
  copy,
}: {
  mic: Microphone;
  prefs: StudioPrefs;
  update: (p: Partial<StudioPrefs>) => void;
  copy: StudioCopy;
}) {
  const t = copy.studio.room;
  const labels: Record<string, string> = copy.studio.room.settings;
  const applied = mic.checks;
  return (
    <Card icon={Mic} title={t.micTitle}>
      <DeviceSelect
        id="studio-mic"
        label={t.input}
        value={prefs.micId}
        devices={mic.inputs}
        fallback={t.systemDefault}
        onChange={(id) => update({ micId: id })}
      />
      {mic.state === 'closed' || mic.state === 'error' ? (
        <div className="mt-4 flex flex-wrap items-center gap-3">
          <Button variant="outline" size="sm" onClick={() => void mic.open()}>
            <Mic aria-hidden="true" />
            {t.activate}
          </Button>
          {mic.state === 'error' ? (
            <p role="alert" className="text-destructive flex items-center gap-2 text-sm">
              <OctagonAlert className="size-4" aria-hidden="true" />
              {mic.errorName === 'NotAllowedError' ? t.denied : t.micFailed}
            </p>
          ) : null}
        </div>
      ) : null}
      {applied.length > 0 ? (
        <>
          <p className="label-mono mt-4 mb-2">{t.applied}</p>
          <dl className="text-sm">
            {applied.map((c) => (
              <div
                key={c.id}
                className="border-border flex items-center justify-between border-b py-2"
              >
                <dt className="label-mono">{labels[c.id] ?? c.id}</dt>
                <dd className="flex items-center gap-3">
                  <span>
                    {String(
                      c.value === false ? t.off : c.value === true ? t.on : (c.value ?? t.unknown),
                    )}
                  </span>
                  {c.ok ? (
                    <CircleCheck className="text-ok size-4" aria-label={t.ok} />
                  ) : (
                    <X className="text-destructive size-4" aria-label={t.notOk} />
                  )}
                </dd>
              </div>
            ))}
          </dl>
          {applied.some((c) => !c.ok && c.id !== 'sampleRate' && c.id !== 'channelCount') ? (
            <p role="alert" className="text-warn mt-3 flex items-center gap-2 text-sm">
              <TriangleAlert className="size-4" aria-hidden="true" />
              {t.processingWarning}
            </p>
          ) : null}
        </>
      ) : null}
    </Card>
  );
}

function MixSlider({
  label,
  value,
  onChange,
  offText,
}: {
  label: string;
  value: number | null;
  onChange: (v: number | null) => void;
  offText: string;
}) {
  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-sm sm:flex-nowrap">
      <span className="w-full shrink-0 sm:w-44">{label}</span>
      <input
        type="range"
        min={-30}
        max={0}
        step={1}
        value={value ?? -30}
        disabled={value === null}
        aria-label={label}
        onChange={(e) => onChange(Number(e.target.value))}
        className="accent-accent min-w-0 flex-1"
      />
      <button
        type="button"
        onClick={() => onChange(value === null ? -12 : null)}
        className="label-mono hover:text-fg w-20 text-right outline-none focus-visible:ring-2 focus-visible:ring-accent"
      >
        {value === null ? offText : `${value} dB`}
      </button>
    </div>
  );
}

function LatencyCard({
  prefs,
  fps,
  copy,
  locale,
  calibration,
}: {
  prefs: StudioPrefs;
  fps: number;
  copy: StudioCopy;
  locale: Locale;
  calibration: ReturnType<typeof useCalibration>;
}) {
  const t = copy.studio.latency;
  const [method, setMethod] = useState<LatencyMethod>('clap');
  const record = latencyFor(prefs, prefs.micId, prefs.sinkId);
  const frames = record ? framesAt(record.seconds, fps) : 0;
  const running = calibration.busy === 'latency';
  return (
    <Card
      icon={Timer}
      title={t.title}
      aside={
        // biome-ignore lint/a11y/useSemanticElements: a button group, not a form fieldset
        <div
          role="group"
          aria-label={t.method}
          className="border-border flex rounded-md border p-0.5"
        >
          {(['clap', 'loopback'] as const).map((m) => (
            <button
              key={m}
              type="button"
              aria-pressed={method === m}
              onClick={() => setMethod(m)}
              className={cn(
                'rounded px-3 py-1 text-[0.8125rem] outline-none focus-visible:ring-2 focus-visible:ring-accent',
                method === m ? 'bg-bg border-control-border border text-fg' : 'text-fg-muted',
              )}
            >
              {t[m]}
            </button>
          ))}
        </div>
      }
    >
      <div className="flex flex-wrap items-baseline gap-4">
        <p className="data-mono text-4xl">{record ? `${toMs(record.seconds)} ms` : '—'}</p>
        {record ? (
          <p className="label-mono">{fmt(t.frames, { n: formatNumber(locale, frames, 1), fps })}</p>
        ) : (
          <p className="text-fg-muted text-sm">{t.none}</p>
        )}
      </div>
      {record ? (
        <ul
          className="bg-surface-2 mt-4 flex items-center justify-around rounded-md p-3"
          aria-label={t.readings}
        >
          {keyedReadings(record.samples).map(({ key, value: s }) => (
            <li
              key={key}
              className="data-mono text-fg-muted flex items-center gap-2 text-[0.6875rem]"
            >
              <span className="bg-accent inline-block h-5 w-1" />
              {toMs(s)} ms
            </li>
          ))}
        </ul>
      ) : null}
      <div className="mt-4 flex flex-wrap items-center justify-between gap-3">
        <p className="label-mono">
          {record
            ? fmt(t.summary, {
                n: record.samples.length,
                method: t[record.method],
                at: formatDateTime(locale, record.at),
              })
            : ''}
        </p>
        <Button
          variant="outline"
          disabled={calibration.busy !== null}
          onClick={() => void calibration.testLatency(method)}
        >
          <RotateCcw aria-hidden="true" />
          {running ? t.running : record ? t.repeat : t.start}
        </Button>
      </div>
      {calibration.error ? (
        <p role="alert" className="text-destructive mt-3 text-sm">
          {t.errors[calibration.error]}
        </p>
      ) : null}
      <p className="text-fg-muted mt-4 text-sm">
        {method === 'clap' ? t.helpClap : t.helpLoopback}
      </p>
    </Card>
  );
}

export default function StudioControlRoom({
  slug,
  view,
  copy,
  locale,
  canEdit,
}: {
  slug: string;
  view: StudioView;
  copy: StudioCopy;
  locale: Locale;
  canEdit: boolean;
}) {
  const t = copy.studio;
  const [prefs, update] = usePrefs();
  const mic = useMicrophone(prefs, update);
  const calibration = useCalibration(mic, prefs, update);
  const noise = prefs.noise;
  const noiseOk = noise ? noise.db <= -60 : null;
  void canEdit;
  const fillNoise = noise ? meterFraction(noise.db, -90) : 0;

  return (
    <div className="min-h-[calc(100dvh-4rem)]">
      <StudioHeader slug={slug} view={view} title={t.room.title} kicker={t.kicker}>
        <StudioTabs slug={slug} active="room" take={null} copy={copy} />
        <a
          href={studioHref(slug, 'reader')}
          className="bg-primary text-primary-fg inline-flex h-10 items-center gap-2 rounded-md px-4 text-sm font-medium hover:opacity-90"
        >
          {t.room.backToReader}
        </a>
      </StudioHeader>
      <div className="grid grid-cols-[minmax(0,1fr)] gap-6 p-4 sm:p-6 xl:grid-cols-2">
        <div className="space-y-6">
          <MicCard mic={mic} prefs={prefs} update={update} copy={copy} />
          <Card icon={Headphones} title={t.room.outputTitle}>
            {mic.canChooseOutput ? (
              <DeviceSelect
                id="studio-sink"
                label={t.room.output}
                value={prefs.sinkId}
                devices={mic.outputs}
                fallback={t.room.systemDefault}
                onChange={(id) => void mic.setSink(id)}
              />
            ) : (
              <p className="text-fg-muted flex items-start gap-2 text-sm">
                <TriangleAlert className="text-warn mt-0.5 size-4 shrink-0" aria-hidden="true" />
                {t.room.sinkUnsupported}
              </p>
            )}
            <p className="label-mono mt-4 mb-3">{t.room.mixTitle}</p>
            <div className="space-y-3">
              <MixSlider
                label={t.room.mixAnimatic}
                value={prefs.mixAnimaticDb}
                onChange={(v) => update({ mixAnimaticDb: v ?? -6 })}
                offText={t.room.off}
              />
              <MixSlider
                label={t.room.mixReference}
                value={prefs.mixReferenceDb}
                onChange={(v) => update({ mixReferenceDb: v })}
                offText={t.room.off}
              />
              <MixSlider
                label={t.room.mixLive}
                value={prefs.mixLiveDb}
                onChange={(v) => update({ mixLiveDb: v })}
                offText={t.room.off}
              />
            </div>
          </Card>
          <Card icon={ListChecks} title={t.room.beforeTitle}>
            <Checklist mic={mic} prefs={prefs} copy={copy} locale={locale} />
          </Card>
        </div>
        <div className="space-y-6">
          <Card icon={Activity} title={t.room.levelTitle}>
            <LevelBar
              peakDb={mic.meter.peakDb}
              holdDb={mic.meter.holdDb}
              label={t.room.levelTitle}
            />
            <div className="data-mono text-fg-muted mt-1 flex justify-between text-[0.625rem]">
              {['-60', '-50', '-40', '-30', '-20', '-10', '0'].map((n) => (
                <span key={n}>{n}</span>
              ))}
            </div>
            <div className="bg-surface-2 mt-4 flex items-center justify-between gap-3 rounded-md px-4 py-3">
              <LevelVerdict mic={mic} copy={copy} locale={locale} />
              {mic.meter.clipped ? (
                <Button variant="outline" size="sm" onClick={mic.clearClip}>
                  <X aria-hidden="true" />
                  {t.level.clear}
                </Button>
              ) : null}
            </div>
            <p className="label-mono mt-3 normal-case tracking-normal">{t.level.legend}</p>
          </Card>
          <Card icon={Waves} title={t.noise.title}>
            <div className="flex flex-wrap items-baseline gap-4">
              <p className="data-mono text-4xl">
                {noise ? `${formatNumber(locale, noise.db, 0)} dBFS` : '—'}
              </p>
              {noise ? (
                <p
                  className={cn(
                    'flex items-center gap-2 text-sm',
                    noiseOk ? 'text-ok' : 'text-warn',
                  )}
                >
                  {noiseOk ? (
                    <CircleCheck className="size-4" aria-hidden="true" />
                  ) : (
                    <TriangleAlert className="size-4" aria-hidden="true" />
                  )}
                  {noiseOk ? t.noise.below : t.noise.above}
                </p>
              ) : (
                <p className="text-fg-muted text-sm">{t.noise.none}</p>
              )}
            </div>
            <div className="bg-surface-2 relative mt-4 h-1.5 overflow-hidden rounded-full">
              <div className="bg-fg-muted h-full" style={{ width: `${fillNoise * 100}%` }} />
              <div
                className="bg-warn absolute top-0 h-full w-0.5"
                style={{ left: `${meterFraction(-60, -90) * 100}%` }}
              />
            </div>
            <div className="mt-4 flex flex-wrap items-center justify-between gap-3">
              <p className="label-mono">
                {noise
                  ? fmt(t.noise.when, { at: formatDateTime(locale, noise.at) })
                  : t.noise.scale}
              </p>
              <Button
                variant="outline"
                disabled={calibration.busy !== null}
                onClick={() => void calibration.measureNoise(5)}
              >
                <Timer aria-hidden="true" />
                {calibration.busy === 'noise'
                  ? fmt(t.noise.measuring, { s: calibration.countdown ?? 0 })
                  : t.noise.measure}
              </Button>
            </div>
            {calibration.error && calibration.busy === null ? (
              <p role="alert" className="text-destructive mt-3 text-sm">
                {calibration.error === 'mic' ? t.room.micFailed : t.noise.failed}
              </p>
            ) : null}
          </Card>
          <LatencyCard
            prefs={prefs}
            fps={view.project.fps}
            copy={copy}
            locale={locale}
            calibration={calibration}
          />
        </div>
      </div>
    </div>
  );
}

/** The reader's right column: devices and level, small (spec §4.1). */
export function CompactControl({
  slug,
  mic,
  prefs,
  update,
  copy,
  locale,
  take,
}: {
  slug: string;
  mic: Microphone;
  prefs: StudioPrefs;
  update: (p: Partial<StudioPrefs>) => void;
  copy: StudioCopy;
  locale: Locale;
  take: string | null;
}) {
  const t = copy.studio;
  return (
    <section aria-label={t.room.compact} className="space-y-4">
      <div className="flex items-center justify-between">
        <p className="label-mono">{t.room.compact}</p>
        <a href={studioHref(slug, 'room', take)} className="label-mono hover:text-fg">
          {t.room.open} ↗
        </a>
      </div>
      <DeviceSelect
        id="studio-mic-compact"
        label={t.room.micShort}
        value={prefs.micId}
        devices={mic.inputs}
        fallback={t.room.systemDefault}
        onChange={(id) => update({ micId: id })}
        icon={Mic}
      />
      {mic.canChooseOutput ? (
        <DeviceSelect
          id="studio-sink-compact"
          label={t.room.outputShort}
          value={prefs.sinkId}
          devices={mic.outputs}
          fallback={t.room.systemDefault}
          onChange={(id) => void mic.setSink(id)}
          icon={Headphones}
        />
      ) : null}
      <div>
        <p className="label-mono mb-2">{t.room.levelShort}</p>
        <LevelBar peakDb={mic.meter.peakDb} holdDb={mic.meter.holdDb} label={t.room.levelTitle} />
        <div className="mt-2">
          <LevelVerdict mic={mic} copy={copy} locale={locale} />
        </div>
      </div>
      {mic.state !== 'ready' ? (
        <Button variant="outline" size="sm" onClick={() => void mic.open()}>
          <Mic aria-hidden="true" />
          {t.room.activate}
        </Button>
      ) : null}
      <div>
        <p className="label-mono mb-2">{t.room.beforeShort}</p>
        <Checklist mic={mic} prefs={prefs} copy={copy} locale={locale} />
      </div>
    </section>
  );
}

/** Stable keys for the positional readings: the value plus its n-th occurrence (no index keys). */
function keyedReadings(samples: readonly number[]): { key: string; value: number }[] {
  const seen = new Map<number, number>();
  return samples.map((value) => {
    const n = (seen.get(value) ?? 0) + 1;
    seen.set(value, n);
    return { key: `${value}-${n}`, value };
  });
}
