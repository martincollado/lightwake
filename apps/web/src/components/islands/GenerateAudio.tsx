// SPDX-License-Identifier: AGPL-3.0-or-later
// README phase 5 · «Generate music» (the music track) and «Generate effect» (a cue). The same
// three explicit steps as images and voice (ADR-013): the form only ESTIMATES (nothing is sent or
// spent), the shared budget dialog approves, and a separate «Generate now» click runs it. The
// result arrives as a new music piece or as a candidate of the cue; nothing is applied by itself.
import { Info, Loader, TriangleAlert } from 'lucide-react';
import { useEffect, useState } from 'react';
import { ApiError, browserApi } from '../../lib/api.ts';
import {
  firstAvailable,
  type GenerateKind,
  type GenerateSetup,
  generationTarget,
  looksNotEnglish,
  type MusicChoice,
  musicChoices,
  musicRequest,
  parseSeconds,
  requestProblem,
  runResult,
  sfxChoice,
  sfxRequest,
} from '../../lib/audioGenerate.ts';
import { type BudgetedGeneration, toSpendRow } from '../../lib/frames.ts';
import { fmt, type Locale, type Messages } from '../../lib/i18n/index.ts';
import { formatCost } from '../../lib/spend.ts';
import type { SpendSummary } from '../../lib/types.ts';
import { Button } from '../ui/button.tsx';
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogTitle,
} from '../ui/dialog.tsx';
import { Input, Label, NativeSelect, Textarea } from '../ui/input.tsx';
import BudgetDialog from './BudgetDialog.tsx';

export type GenerateAudioCopy = Pick<Messages, 'audio' | 'spend' | 'common' | 'errors'> & {
  access?: Pick<Messages['access'], 'blocked'>;
};

type Step =
  | { kind: 'closed' }
  | { kind: 'form' }
  | { kind: 'estimating' }
  | { kind: 'budget'; generation: BudgetedGeneration }
  | { kind: 'approved'; generation: BudgetedGeneration }
  | { kind: 'running'; generation: BudgetedGeneration };

export interface GeneratedOutcome {
  kind: GenerateKind;
  /** The run completed: refresh the timeline. A failed run is recorded in Spend. */
  ok: boolean;
  /** Music: the new piece took the lane because the project had none. */
  active: boolean;
  /** Why it failed, already in the person's language. */
  error?: string;
}

export default function GenerateAudio({
  kind,
  open,
  onClose,
  onGenerated,
  slug,
  projectTitle,
  locale,
  copy,
  defaults,
  cue,
}: {
  kind: GenerateKind;
  open: boolean;
  onClose: () => void;
  onGenerated: (outcome: GeneratedOutcome) => void;
  slug: string;
  projectTitle: string;
  locale: Locale;
  copy: GenerateAudioCopy;
  defaults: { prompt: string; seconds: number };
  cue?: { id: string; name: string };
}) {
  const t = copy.audio.generate;
  const text = kind === 'music' ? t.music : t.sfx;
  const [step, setStep] = useState<Step>({ kind: 'closed' });
  const [setup, setSetup] = useState<(GenerateSetup & { network: boolean }) | null>(null);
  const [summary, setSummary] = useState<SpendSummary | null>(null);
  const [choiceId, setChoiceId] = useState<string>('lyria');
  const [prompt, setPrompt] = useState(defaults.prompt);
  const [seconds, setSeconds] = useState(String(defaults.seconds));
  const [instrumental, setInstrumental] = useState(true);
  const [name, setName] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  // Each opening starts from the project's defaults and reads what the instance can do.
  useEffect(() => {
    if (!open) {
      setStep({ kind: 'closed' });
      return;
    }
    setStep({ kind: 'form' });
    setError(null);
    setPrompt(defaults.prompt);
    setSeconds(String(defaults.seconds));
    setName('');
    let cancelled = false;
    browserApi()
      .settings()
      .then((s) => {
        if (cancelled) return;
        const next = {
          backend: s.ai_backend?.backend ?? 'keys',
          keys: s.provider_keys,
          network: s.ai_network_enabled,
        } as const;
        setSetup(next);
        const first = firstAvailable(kind === 'music' ? musicChoices(next) : [sfxChoice(next)]);
        setChoiceId(first?.id ?? (kind === 'music' ? 'lyria' : 'elevenlabs'));
      })
      .catch(() => !cancelled && setSetup({ backend: 'keys', keys: [], network: false }));
    return () => {
      cancelled = true;
    };
  }, [open, kind, defaults.prompt, defaults.seconds]);

  const choices: MusicChoice[] = setup
    ? kind === 'music'
      ? musicChoices(setup)
      : [sfxChoice(setup)]
    : [];
  const choice = choices.find((c) => c.id === choiceId) ?? null;
  const secondsN = parseSeconds(seconds);
  const lyria = kind === 'music' && choice?.id === 'lyria';
  const problem = requestProblem(kind, choice, prompt, secondsN);
  const money = (value: number | null) => formatCost(locale, value, copy.common.notRecorded);
  // shown whenever ElevenLabs is out of reach, not only once it is selected (it is disabled)
  const needsKey = choices.some((c) => c.unavailable === 'needsKey');

  const describe = (e: unknown, fallback: string) => {
    if (e instanceof ApiError) {
      if (e.code === 'spend_owner_only') return copy.spend.ownerOnly;
      if (e.code === 'spend_user_cap') return copy.spend.userCap;
      if (e.status === 402) return copy.spend.overCap;
      return copy.errors[e.kind] ?? fallback;
    }
    return fallback;
  };

  async function estimate(event: React.SyntheticEvent) {
    event.preventDefault();
    if (problem !== null || choice === null || (secondsN === null && !lyria)) {
      setError(problem ? t.errors[problem] : t.errors.seconds);
      return;
    }
    setError(null);
    setStep({ kind: 'estimating' });
    try {
      const api = browserApi();
      const current = await api.spendSummary(); // first: a failure must not leave a budget row
      const request =
        kind === 'music'
          ? musicRequest(choice, {
              prompt,
              seconds: secondsN ?? 30,
              instrumental,
              name: name.trim() || undefined,
            })
          : sfxRequest({ cueId: cue?.id ?? '', text: prompt, seconds: secondsN ?? 1 });
      const generation = await api.budgetGeneration(slug, request);
      setSummary(current);
      setStep({ kind: 'budget', generation });
    } catch (e) {
      setError(describe(e, t.errors.estimateFailed));
      setStep({ kind: 'form' });
    }
  }

  async function approve() {
    if (step.kind !== 'budget') return;
    setBusy(true);
    setError(null);
    try {
      await browserApi().approveGeneration(slug, step.generation.id);
      setStep({ kind: 'approved', generation: { ...step.generation, status: 'approved' } });
    } catch (e) {
      setError(describe(e, t.errors.approveFailed));
    } finally {
      setBusy(false);
    }
  }

  /** Closing the budget (Cancel): the estimate stays recorded, as discarded. */
  async function cancelBudget() {
    if (step.kind !== 'budget') return;
    const id = step.generation.id;
    setStep({ kind: 'closed' });
    onClose();
    try {
      await browserApi().discardGeneration(slug, id);
    } catch {
      // still listed as budgeted in Spend, where it can be discarded
    }
  }

  async function discardApproved() {
    if (step.kind !== 'approved') return;
    const id = step.generation.id;
    setStep({ kind: 'closed' });
    onClose();
    try {
      await browserApi().discardGeneration(slug, id);
    } catch {
      // see Spend
    }
  }

  async function run() {
    if (step.kind !== 'approved') return;
    const generation = step.generation;
    setStep({ kind: 'running', generation });
    setError(null);
    try {
      const response = await browserApi().runGeneration(slug, generation.id);
      const fresh = await browserApi().audio(slug);
      const result = runResult(response, fresh.music_versions ?? []);
      setStep({ kind: 'closed' });
      onClose();
      onGenerated(
        result.ok
          ? { kind, ok: true, active: result.activated }
          : { kind, ok: false, active: false, error: t.errors.runFailed },
      );
    } catch (e) {
      setStep({ kind: 'closed' });
      onClose();
      onGenerated({ kind, ok: false, active: false, error: describe(e, t.errors.runFailed) });
    }
  }

  const budgeted = step.kind === 'budget' ? step.generation : null;
  const approved = step.kind === 'approved' || step.kind === 'running' ? step.generation : null;
  const targetLabels = { music: t.music.target, cue: t.sfx.target };

  return (
    <>
      <Dialog
        open={step.kind === 'form' || step.kind === 'estimating'}
        onOpenChange={(next) => !next && step.kind === 'form' && onClose()}
      >
        <DialogContent closeLabel={copy.common.close}>
          <DialogTitle>{text.title}</DialogTitle>
          <DialogDescription>{text.intro}</DialogDescription>
          <form onSubmit={estimate} className="mt-4 space-y-4">
            <p className="flex gap-2 rounded-md border border-border bg-surface-2 p-2 text-xs text-fg-muted">
              <Info className="mt-0.5 size-4 shrink-0 text-info" aria-hidden="true" />
              {kind === 'music' ? t.music.realFirst : t.sfx.recordFirst}
            </p>
            {kind === 'sfx' ? <p className="text-xs text-warn">{t.sfx.fakeWarning}</p> : null}

            {kind === 'music' ? (
              <div>
                <Label htmlFor="gen-provider">{t.music.provider}</Label>
                <NativeSelect
                  id="gen-provider"
                  value={choiceId}
                  onChange={(event) => setChoiceId(event.target.value)}
                >
                  {choices.map((c) => (
                    <option key={c.id} value={c.id} disabled={c.unavailable !== null}>
                      {t.music.providers[c.id]}
                      {c.unavailable === 'needsVertex' ? ` · ${t.needsVertex}` : ''}
                      {c.unavailable === 'needsKey' ? ` · ${t.noKey}` : ''}
                    </option>
                  ))}
                </NativeSelect>
              </div>
            ) : null}
            {needsKey ? (
              <p className="flex items-center gap-2 text-sm text-warn" role="status">
                <TriangleAlert className="size-4 shrink-0" aria-hidden="true" />
                <span>{t.noKey}.</span>
                <a href="/ajustes" className="underline">
                  {t.noKeyLink}
                </a>
              </p>
            ) : null}

            <div>
              <Label htmlFor="gen-prompt">{text.prompt}</Label>
              <Textarea
                id="gen-prompt"
                className="min-h-28"
                value={prompt}
                onChange={(event) => setPrompt(event.target.value)}
              />
              {kind === 'music' ? (
                <p className="mt-1 text-xs text-fg-muted">{t.music.promptHint}</p>
              ) : null}
              {lyria && looksNotEnglish(prompt) ? (
                <p className="mt-1 text-xs text-warn">{t.music.lyriaEnglish}</p>
              ) : null}
            </div>

            {lyria ? (
              <p className="text-xs text-fg-muted">{t.music.lyriaClip}</p>
            ) : (
              <div>
                <Label htmlFor="gen-seconds">{text.duration}</Label>
                <Input
                  id="gen-seconds"
                  inputMode="decimal"
                  className="w-32"
                  value={seconds}
                  onChange={(event) => setSeconds(event.target.value)}
                />
                <p className="mt-1 text-xs text-fg-muted">{text.durationHint}</p>
              </div>
            )}
            {kind === 'music' ? (
              <>
                {!lyria ? (
                  <label className="flex items-center gap-2 text-sm">
                    <input
                      type="checkbox"
                      className="size-4 accent-[var(--accent)]"
                      checked={instrumental}
                      onChange={(event) => setInstrumental(event.target.checked)}
                    />
                    {t.music.instrumental}
                  </label>
                ) : null}
                <div>
                  <Label htmlFor="gen-name">{t.music.name}</Label>
                  <Input
                    id="gen-name"
                    value={name}
                    placeholder={t.music.namePlaceholder}
                    onChange={(event) => setName(event.target.value)}
                  />
                </div>
              </>
            ) : null}

            <p aria-live="polite" className="min-h-5 text-sm text-destructive">
              {error}
            </p>
            <div className="flex justify-end gap-2">
              <DialogClose asChild>
                <Button type="button" variant="ghost" disabled={step.kind === 'estimating'}>
                  {copy.common.cancel}
                </Button>
              </DialogClose>
              <Button
                type="submit"
                disabled={step.kind === 'estimating' || problem === 'provider' || setup === null}
              >
                {step.kind === 'estimating' ? t.music.estimating : t.music.estimate}
              </Button>
            </div>
          </form>
        </DialogContent>
      </Dialog>

      <BudgetDialog
        row={budgeted ? toSpendRow(budgeted, { slug, title: projectTitle }) : null}
        cap={summary?.cap ?? null}
        committed={summary?.committed ?? 0}
        locale={locale}
        copy={copy}
        busy={busy}
        error={error}
        targetText={
          budgeted ? generationTarget(budgeted, targetLabels, cue?.name ?? null) : undefined
        }
        onApprove={() => void approve()}
        onClose={() => void cancelBudget()}
        onRequested={() => {
          // The estimate stays budgeted: the owner approves it from Spend.
          setStep({ kind: 'closed' });
          onClose();
        }}
        extra={
          budgeted ? (
            <p className="data-mono mt-4 max-h-24 overflow-y-auto rounded-md border border-border bg-surface-2 p-2 text-xs whitespace-pre-wrap">
              {prompt.trim()}
            </p>
          ) : null
        }
      />

      <Dialog
        open={approved !== null}
        onOpenChange={(next) => {
          // Closing keeps the approval (Spend lists it); discarding is its own button.
          if (!next && step.kind === 'approved') {
            setStep({ kind: 'closed' });
            onClose();
          }
        }}
      >
        <DialogContent closeLabel={copy.common.close}>
          <DialogTitle>{t.approved.title}</DialogTitle>
          <DialogDescription>
            {fmt(t.approved.body, { cost: money(approved?.estimated_cost ?? null) })}
          </DialogDescription>
          {setup && !setup.network ? (
            <p className="mt-3 text-sm text-warn">{t.approved.networkOff}</p>
          ) : null}
          {step.kind === 'running' ? (
            <p className="mt-3 flex items-center gap-2 text-sm text-fg-muted" role="status">
              <Loader className="size-4 animate-spin" aria-hidden="true" />
              {t.approved.runningHint}
            </p>
          ) : null}
          <div className="mt-5 flex flex-wrap justify-end gap-2">
            <Button
              variant="ghost"
              disabled={step.kind === 'running'}
              onClick={() => void discardApproved()}
            >
              {t.approved.discard}
            </Button>
            <DialogClose asChild>
              <Button variant="outline" disabled={step.kind === 'running'}>
                {copy.common.close}
              </Button>
            </DialogClose>
            <Button
              disabled={step.kind !== 'approved' || !setup?.network}
              title={setup?.network ? undefined : copy.spend.runDisabled}
              onClick={() => void run()}
            >
              {step.kind === 'running'
                ? t.approved.running
                : fmt(t.approved.run, { cost: money(approved?.estimated_cost ?? null) })}
            </Button>
          </div>
        </DialogContent>
      </Dialog>
    </>
  );
}
