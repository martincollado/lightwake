// SPDX-License-Identifier: AGPL-3.0-or-later
// Ajustes del proyecto · Estilo de viñetas (Pen E101a–E101d, M101). Picking a preset saves it at
// once; «Estilo propio» opens the editor, where «Mejorar con IA» proposes a rewrite (its price is
// shown first, the cost is recorded in Gasto) and «Guardar estilo» saves. The preset texts come
// from the server, never from a copy here.
import { Check, ImageOff, Loader2, PenLine, RefreshCw, Sparkles, X } from 'lucide-react';
import { useEffect, useMemo, useState } from 'react';
import { ApiError, browserApi } from '../../lib/api.ts';
import { formatCost } from '../../lib/brief.ts';
import { formatDateTime } from '../../lib/format.ts';
import {
  FRAME_STYLE_MAX,
  FRAME_STYLE_PRESETS,
  type FrameStylePreset,
  improveReady,
  type StyleEstimate,
  type StyleProposal,
  sampleSrc,
} from '../../lib/frameStyles.ts';
import { fmt, type Locale, type Messages } from '../../lib/i18n/index.ts';
import { Button } from '../ui/button.tsx';
import { Label, Textarea } from '../ui/input.tsx';

export type FrameStyleCopy = Pick<Messages, 'projectSettings' | 'quality' | 'errors'>;

interface Props {
  slug: string;
  locale: Locale;
  canEdit: boolean;
  preset: FrameStylePreset;
  frameStyle: string;
  /** What each preset adds to the prompt, from the server. */
  fragments: Partial<Record<FrameStylePreset, string>>;
  copy: FrameStyleCopy;
}

const ESTIMATE_STEP = 200;

function errorText(copy: FrameStyleCopy, e: unknown, fallback: 'generic' | 'saveFailed') {
  const t = copy.projectSettings.errors;
  if (e instanceof ApiError) {
    switch (e.code) {
      case 'assistant_unpriced':
        return t.unpriced;
      case 'assistant_cap':
        return t.cap;
      case 'assistant_off':
        return t.off;
      case 'spend_owner_only':
      case 'spend_user_cap':
        return t.spend;
      case 'guardrail_blocked':
        return copy.quality.guardrail.askBlocked;
      case 'guardrail_error':
        return copy.quality.guardrail.askFailed;
      case 'provider_error':
        return t.provider;
    }
    if (e.status === 502) return t.provider;
    return copy.errors[e.kind] ?? t[fallback];
  }
  return t[fallback];
}

function Sample({
  preset,
  name,
  copy,
}: {
  preset: FrameStylePreset;
  name: string;
  copy: FrameStyleCopy;
}) {
  const [broken, setBroken] = useState(false);
  const t = copy.projectSettings;
  if (preset === 'custom' || broken) {
    return (
      <div className="bg-surface-2 text-fg-muted flex aspect-video w-full flex-col items-center justify-center gap-2">
        {preset === 'custom' ? (
          <PenLine className="size-5" aria-hidden />
        ) : (
          <ImageOff className="size-5" aria-hidden />
        )}
        <span className="label-mono text-[0.625rem]">{t.noSample}</span>
      </div>
    );
  }
  return (
    <img
      src={sampleSrc(preset)}
      alt={fmt(t.sampleAlt, { name })}
      loading="lazy"
      className="aspect-video w-full object-cover"
      onError={() => setBroken(true)}
      // an image that failed before hydration fires no onError: check it once mounted
      ref={(img) => {
        if (img?.complete && img.naturalWidth === 0) setBroken(true);
      }}
    />
  );
}

export default function FrameStyleSettings({
  slug,
  locale,
  canEdit,
  preset: initialPreset,
  frameStyle,
  fragments,
  copy,
}: Props) {
  const t = copy.projectSettings;
  const api = useMemo(() => browserApi(), []);
  const [saved, setSaved] = useState({ preset: initialPreset, text: frameStyle });
  const [selected, setSelected] = useState<FrameStylePreset>(initialPreset);
  const [text, setText] = useState(frameStyle);
  const [savedAt, setSavedAt] = useState<string | null>(null);
  const [busy, setBusy] = useState<'save' | 'improve' | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [estimate, setEstimate] = useState<StyleEstimate | null>(null);
  const [estimatedBucket, setEstimatedBucket] = useState<number | null>(null);
  const [proposal, setProposal] = useState<StyleProposal | null>(null);

  const dirty = selected !== saved.preset || (selected === 'custom' && text !== saved.text);

  // the price of «Mejorar con IA», before anything is sent (it moves with the text length)
  const bucket = Math.ceil(Math.max(text.length, 1) / ESTIMATE_STEP) * ESTIMATE_STEP;
  useEffect(() => {
    if (!canEdit || selected !== 'custom') return;
    let live = true;
    setEstimatedBucket(null);
    api.frameStyleEstimate(slug, Math.min(bucket, FRAME_STYLE_MAX)).then(
      (e) => {
        if (!live) return;
        setEstimate(e);
        setEstimatedBucket(bucket);
      },
      () => live && setEstimate(null),
    );
    return () => {
      live = false;
    };
  }, [api, slug, bucket, canEdit, selected]);

  const cost =
    estimate?.paid && estimate.estimated_cost !== null
      ? formatCost(locale, estimate.estimated_cost, estimate.unit)
      : null;

  async function save(preset: FrameStylePreset, ownText: string) {
    if (preset === 'custom' && !ownText.trim()) {
      setError(t.errors.customEmpty);
      return;
    }
    setBusy('save');
    setError(null);
    try {
      const patch: Record<string, unknown> = { frame_style_preset: preset };
      if (preset === 'custom') patch.frame_style = ownText.trim();
      await api.patchProject(slug, patch);
      setSaved({ preset, text: preset === 'custom' ? ownText.trim() : saved.text });
      if (preset === 'custom') setText(ownText.trim());
      setSavedAt(new Date().toISOString());
    } catch (e) {
      setError(errorText(copy, e, 'saveFailed'));
    } finally {
      setBusy(null);
    }
  }

  function pick(preset: FrameStylePreset) {
    if (!canEdit || busy) return;
    setSelected(preset);
    setProposal(null);
    setError(null);
    if (preset !== 'custom') void save(preset, text);
  }

  const canImprove = improveReady(estimate, estimatedBucket, bucket);

  async function improve() {
    if (!text.trim() || !canImprove) return;
    setBusy('improve');
    setError(null);
    try {
      setProposal(await api.improveFrameStyle(slug, text, locale));
    } catch (e) {
      setError(errorText(copy, e, 'generic'));
    } finally {
      setBusy(null);
    }
  }

  const status = dirty
    ? { tone: 'text-warn', text: t.dirty }
    : savedAt
      ? { tone: 'text-ok', text: fmt(t.savedAt, { when: formatDateTime(locale, savedAt) }) }
      : null;
  const added = selected === 'custom' ? null : fragments[selected];

  return (
    <section aria-labelledby="frame-style-heading" className="flex flex-col gap-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div className="flex max-w-3xl flex-col gap-1.5">
          <h2 id="frame-style-heading" className="label-mono">
            {t.section}
          </h2>
          <p className="text-fg-muted text-sm leading-relaxed">{t.explain}</p>
        </div>
        {status ? (
          <p role="status" className={`${status.tone} text-xs font-medium`}>
            {status.text}
          </p>
        ) : null}
      </div>

      {!canEdit ? <p className="text-fg-muted text-sm">{t.readOnly}</p> : null}

      <fieldset
        disabled={!canEdit || busy === 'save'}
        className="grid grid-cols-1 gap-3 @lg:grid-cols-2 @3xl:grid-cols-3 @3xl:gap-4"
      >
        <legend className="sr-only">{t.section}</legend>
        {FRAME_STYLE_PRESETS.map((key) => {
          const on = selected === key;
          const meta = t.presets[key];
          return (
            <label
              key={key}
              className={`bg-surface has-focus-visible:ring-accent relative flex cursor-pointer flex-col overflow-hidden rounded-lg transition-colors has-focus-visible:ring-2 has-disabled:cursor-default ${
                on ? 'border-accent border-2' : 'border-border hover:border-control-border border'
              }`}
            >
              <input
                type="radio"
                name="frame-style"
                value={key}
                checked={on}
                onChange={() => pick(key)}
                className="sr-only"
              />
              <Sample preset={key} name={meta.name} copy={copy} />
              {on && saved.preset === key ? (
                <span className="bg-accent text-accent-fg absolute top-3 left-3 inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[0.6875rem] font-semibold">
                  <Check className="size-3" aria-hidden />
                  {t.inUse}
                </span>
              ) : null}
              <span className="flex flex-col gap-1.5 p-3 @3xl:px-4 @3xl:pt-3.5 @3xl:pb-4">
                <span className="flex items-center gap-2">
                  <span className="font-display min-w-0 flex-1 text-sm font-semibold @3xl:text-base">
                    {meta.name}
                  </span>
                  <span
                    aria-hidden
                    className={`size-4 shrink-0 rounded-full ${on ? 'border-accent border-[5px]' : 'border-control-border border-[1.5px]'}`}
                  />
                </span>
                <span className="text-fg-muted hidden text-xs leading-relaxed @3xl:block">
                  {meta.desc}
                </span>
              </span>
            </label>
          );
        })}
      </fieldset>

      {added ? (
        <div className="border-border bg-surface flex flex-col gap-2.5 rounded-lg border p-4">
          <p className="text-sm font-medium">{t.addedTitle}</p>
          <p className="font-mono text-xs leading-relaxed">{added}</p>
          <p className="text-fg-muted text-[0.6875rem]">{t.addedNote}</p>
        </div>
      ) : null}

      {selected === 'custom' ? (
        <div className="border-border bg-surface flex flex-col gap-3 rounded-lg border p-4">
          <Label htmlFor="frame-style-own" className="label-mono">
            {t.ownLabel}
          </Label>
          <Textarea
            id="frame-style-own"
            value={text}
            maxLength={FRAME_STYLE_MAX}
            rows={3}
            readOnly={!canEdit || busy === 'improve'}
            placeholder={t.ownPlaceholder}
            onChange={(e) => setText(e.target.value)}
          />
          <div className="flex flex-wrap items-center gap-2.5">
            <p className="text-fg-muted mr-auto text-xs">
              {text.trim()
                ? fmt(t.ownHelp, {
                    n: text.length.toLocaleString(locale),
                    max: FRAME_STYLE_MAX.toLocaleString(locale),
                  })
                : t.ownEmptyHint}
            </p>
            {canEdit ? (
              <>
                <Button
                  variant="outline"
                  size="sm"
                  disabled={!text.trim() || busy !== null || !canImprove}
                  onClick={improve}
                >
                  {busy === 'improve' ? (
                    <Loader2 className="animate-spin" aria-hidden />
                  ) : (
                    <Sparkles aria-hidden />
                  )}
                  {busy === 'improve'
                    ? t.improving
                    : cost
                      ? fmt(t.improveCost, { cost })
                      : t.improve}
                </Button>
                <Button
                  size="sm"
                  disabled={!dirty || busy !== null}
                  onClick={() => save('custom', text)}
                >
                  <Check aria-hidden />
                  {busy === 'save' ? t.saving : t.save}
                </Button>
              </>
            ) : null}
          </div>
          {proposal ? (
            <div className="border-accent bg-accent-soft flex flex-col gap-2.5 rounded-md border p-3.5">
              <div className="flex flex-wrap items-center gap-2">
                <Sparkles className="text-accent size-3.5" aria-hidden />
                <p className="mr-auto text-sm font-semibold">{t.proposal}</p>
                <p className="text-fg-muted font-mono text-[0.6875rem]">
                  {proposal.cost !== null
                    ? fmt(t.proposalCost, {
                        cost: formatCost(locale, proposal.cost, proposal.unit),
                      })
                    : proposal.offline
                      ? t.proposalFree
                      : null}
                </p>
              </div>
              <p className="font-mono text-xs leading-relaxed">{proposal.prompt}</p>
              <p className="text-fg-muted text-xs leading-relaxed">
                {proposal.why || t.proposalWhy}
              </p>
              <div className="flex flex-wrap gap-2.5">
                <Button
                  size="sm"
                  onClick={() => {
                    setText(proposal.prompt);
                    setProposal(null);
                  }}
                >
                  <Check aria-hidden />
                  {t.use}
                </Button>
                <Button variant="outline" size="sm" onClick={() => setProposal(null)}>
                  <X aria-hidden />
                  {t.discard}
                </Button>
                <Button
                  variant="outline"
                  size="sm"
                  disabled={busy !== null || !canImprove}
                  onClick={improve}
                >
                  <RefreshCw aria-hidden />
                  {cost ? fmt(t.againCost, { cost }) : t.again}
                </Button>
              </div>
            </div>
          ) : null}
        </div>
      ) : null}

      {error ? (
        <p role="alert" className="text-destructive text-sm">
          {error}
        </p>
      ) : null}
    </section>
  );
}
