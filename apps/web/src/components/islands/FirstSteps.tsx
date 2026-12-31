// SPDX-License-Identifier: AGPL-3.0-or-later
// E93c / M93b · «Primeros pasos» on the project summary. The six steps come from the project's real
// rows (lib/firstSteps.ts); the layout follows the page container: a row of cards and the current
// step explained underneath from `@3xl`, a vertical list with the current step open below that.
// «Ocultar» is remembered per person and project in localStorage (there is no prefs endpoint).
import { ArrowRight, Check, ChevronRight, EyeOff, Sparkles } from 'lucide-react';
import { useEffect, useState } from 'react';
import {
  currentStep,
  hiddenKey,
  isHidden,
  progress,
  type Step,
  type StepKey,
} from '../../lib/firstSteps.ts';
import { fmt, type Locale, type Messages, plural } from '../../lib/i18n/index.ts';
import { cn } from '../../lib/utils.ts';
import { assistant } from '../assistant/assistantStore.ts';
import { Button } from '../ui/button.tsx';

export type FirstStepsCopy = Pick<Messages, 'onboarding'>;

interface Props {
  slug: string;
  userId: string;
  steps: Step[];
  /** Shots still marked as examples, for the explanation of the shots step. */
  examples: number;
  canEdit: boolean;
  copy: FirstStepsCopy;
  locale: Locale;
}

/** Where each step's main action goes; `null` for a step with nothing to do (the template). */
function hrefFor(key: StepKey, slug: string): string | null {
  const base = `/p/${encodeURIComponent(slug)}`;
  return {
    template: null,
    // writing the idea in one sentence marks the step done (the vision stage)
    brief: `${base}/textos#idea`,
    shots: `${base}/planos`,
    sites: `${base}/sitios`,
    team: '/ajustes/equipo',
    guide: `${base}/exportar`,
  }[key];
}

/** The round mark of a step: a green tick when done, else an empty ring (accent on the current one). */
function StepMark({ done, current }: { done: boolean; current: boolean }) {
  return done ? (
    <span className="bg-ok text-bg flex size-5 shrink-0 items-center justify-center rounded-full">
      <Check className="size-3" strokeWidth={3} aria-hidden="true" />
    </span>
  ) : (
    <span
      aria-hidden="true"
      className={cn(
        'size-5 shrink-0 rounded-full border-2',
        current ? 'border-accent' : 'border-control-border',
      )}
    />
  );
}

export default function FirstSteps({
  slug,
  userId,
  steps,
  examples,
  canEdit,
  copy,
  locale,
}: Props) {
  const t = copy.onboarding.firstSteps;
  const current = currentStep(steps);
  const [selected, setSelected] = useState<StepKey | null>(current?.key ?? null);
  const [hidden, setHidden] = useState(false);

  useEffect(() => {
    try {
      setHidden(isHidden(window.localStorage.getItem(hiddenKey(userId, slug))));
    } catch {
      /* storage blocked: the card stays */
    }
  }, [userId, slug]);

  if (hidden || !current) return null;

  const { done, total } = progress(steps);
  const shown = steps.find((step) => step.key === selected) ?? current;

  function hide() {
    try {
      window.localStorage.setItem(hiddenKey(userId, slug), '1');
    } catch {
      /* storage blocked: it hides until the next load */
    }
    document.getElementById('first-steps')?.setAttribute('hidden', '');
    setHidden(true);
  }

  const title = (step: Step) =>
    step.key === 'shots' && step.detail.kind === 'noShots'
      ? t.steps.shots.titleNone
      : t.steps[step.key].title;

  const sub = (step: Step): string => {
    const d = step.detail;
    if (d.kind === 'examples') return fmt(t.detail.examples, { n: d.n });
    if (d.kind === 'sites') return plural(locale, t.detail.sites, d.n);
    if (d.kind === 'noShots') return t.detail.noShots;
    if (d.kind === 'done' && step.key === 'template') return t.detail.template;
    if (d.kind === 'done') return t.detail.done;
    return {
      brief: t.detail.briefHint,
      sites: t.detail.siteHint,
      team: t.detail.teamHint,
      guide: t.detail.guideHint,
      shots: t.detail.todo,
      template: t.detail.todo,
    }[step.key];
  };

  const explain = (step: Step): string => {
    if (step.key === 'shots') {
      return step.detail.kind === 'examples'
        ? fmt(t.steps.shots.explain, { n: examples })
        : t.steps.shots.explainNone;
    }
    return t.steps[step.key].explain;
  };

  const actionLabel = (step: Step): string | null => {
    const entry = t.steps[step.key] as { action?: string };
    return entry.action ?? null;
  };
  const hasAssistant = (step: Step) => step.key === 'brief' || step.key === 'shots';
  const assistantLabel = (step: Step) =>
    step.key === 'brief' ? t.steps.brief.assistant : t.steps.shots.assistant;

  const stepState = (step: Step) =>
    step.done ? t.state.done : step.key === current.key ? t.state.current : t.state.pending;

  const actions = (step: Step, full: boolean) => {
    const href = hrefFor(step.key, slug);
    const label = actionLabel(step);
    return (
      <div className={cn('flex flex-wrap gap-2', full && 'flex-col')}>
        {hasAssistant(step) && canEdit && (
          <Button
            variant="outline"
            className={cn(full && 'w-full')}
            onClick={() => assistant.setOpen(true)}
          >
            <Sparkles aria-hidden="true" />
            {assistantLabel(step)}
          </Button>
        )}
        {href && label && (
          <Button asChild className={cn(full && 'w-full')}>
            <a href={href}>
              <ArrowRight aria-hidden="true" />
              {label}
            </a>
          </Button>
        )}
      </div>
    );
  };

  return (
    <section
      aria-labelledby="fs-title"
      className="border-border bg-surface @container rounded-lg border p-4 @3xl:p-5"
    >
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <div className="min-w-0 flex-1">
          <div className="flex items-baseline justify-between gap-3">
            <h2 id="fs-title" className="font-display text-lg @3xl:text-xl">
              {t.title}
            </h2>
            <span className="data-mono text-fg-muted text-xs @3xl:hidden">
              {fmt(t.summaryShort, { done, total })}
            </span>
          </div>
          <p className="text-fg-muted mt-1 hidden text-sm @3xl:block">
            {fmt(t.summary, { done, total })}
          </p>
        </div>
        <div
          role="progressbar"
          aria-label={t.progressLabel}
          aria-valuemin={0}
          aria-valuemax={total}
          aria-valuenow={done}
          className="bg-surface-2 order-last h-1.5 w-full overflow-hidden rounded-full @3xl:order-none @3xl:w-48"
        >
          <div
            className="bg-accent h-full rounded-full"
            style={{ width: `${(done / total) * 100}%` }}
          />
        </div>
        <Button variant="ghost" size="sm" className="hidden @3xl:inline-flex" onClick={hide}>
          <EyeOff aria-hidden="true" />
          {t.hide}
        </Button>
      </div>

      {/* Wide container: six cards in a row, the chosen step explained underneath. */}
      <div className="hidden @3xl:block">
        <ol aria-label={t.stepsLabel} className="mt-4 grid grid-cols-6 gap-3">
          {steps.map((step, index) => {
            const isCurrent = step.key === current.key;
            const isShown = step.key === shown.key;
            return (
              <li key={step.key}>
                <button
                  type="button"
                  aria-current={isCurrent ? 'step' : undefined}
                  aria-pressed={isShown}
                  onClick={() => setSelected(step.key)}
                  className={cn(
                    'flex h-full w-full flex-col items-start gap-2 rounded-md border p-3 text-left outline-none focus-visible:ring-2 focus-visible:ring-accent',
                    isShown ? 'border-accent border-2 bg-surface-2' : 'border-border',
                    !step.done && !isCurrent && 'text-fg-muted',
                  )}
                >
                  <span className="flex items-center gap-2">
                    <StepMark done={step.done} current={isCurrent} />
                    <span className="data-mono text-fg-muted text-[0.6875rem]">{index + 1}</span>
                    <span className="sr-only">{stepState(step)}</span>
                  </span>
                  <span className={cn('text-sm', (step.done || isCurrent) && 'text-fg')}>
                    {title(step)}
                  </span>
                  <span className="text-fg-muted text-xs">{sub(step)}</span>
                </button>
              </li>
            );
          })}
        </ol>
        <div className="bg-bg mt-4 flex flex-wrap items-center justify-between gap-4 rounded-md p-4">
          <div className="min-w-0 flex-1 basis-80">
            <p className="label-mono text-accent text-[0.625rem]">
              {fmt(t.stepWord, { n: steps.indexOf(shown) + 1 })} · {title(shown)}
            </p>
            <p className="mt-1.5 text-sm leading-relaxed">{explain(shown)}</p>
          </div>
          {actions(shown, false)}
        </div>
      </div>

      {/* Narrow container: a list; the chosen step opens in place with a full-width action. */}
      <ol aria-label={t.stepsLabel} className="mt-3 flex flex-col @3xl:hidden">
        {steps.map((step) => {
          const isCurrent = step.key === current.key;
          const open = step.key === shown.key && !step.done;
          return (
            <li key={step.key}>
              {open ? (
                <div className="bg-bg my-1 rounded-md p-3">
                  <div className="flex min-h-11 items-center gap-3">
                    <StepMark done={step.done} current={isCurrent} />
                    <span className="flex-1 text-[0.9375rem] font-medium">{title(step)}</span>
                  </div>
                  <p className="text-fg-muted mt-1 mb-3 text-sm leading-relaxed">{explain(step)}</p>
                  {actions(step, true)}
                </div>
              ) : (
                <button
                  type="button"
                  aria-current={isCurrent ? 'step' : undefined}
                  onClick={() => setSelected(step.key)}
                  className="flex min-h-12 w-full items-center gap-3 rounded-md px-3 text-left outline-none focus-visible:ring-2 focus-visible:ring-accent"
                >
                  <StepMark done={step.done} current={isCurrent} />
                  <span className={cn('flex-1 text-[0.9375rem]', !step.done && 'text-fg-muted')}>
                    {title(step)}
                  </span>
                  <span className="sr-only">{stepState(step)}</span>
                  <ChevronRight className="text-fg-muted size-4" aria-hidden="true" />
                </button>
              )}
            </li>
          );
        })}
      </ol>
      <button
        type="button"
        onClick={hide}
        className="text-fg-muted hover:text-fg mt-2 flex min-h-11 items-center px-3 text-sm @3xl:hidden"
      >
        {t.hideLong}
      </button>
    </section>
  );
}
