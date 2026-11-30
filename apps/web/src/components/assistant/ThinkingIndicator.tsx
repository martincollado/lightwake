// SPDX-License-Identifier: AGPL-3.0-or-later
// "Thinking" (DESIGN §6b): `◐ Pensando · 12 s`, the real steps (`✓` done, `●` in progress) with
// the texts the server fixes, and from 20 s a note about how long it usually takes. Adapted from
// the owner's Hovercue chat. A random cinema animation per turn and rotating playful verbs; the
// real status (a step, a running tool) always wins over the verb. Motionless under
// `prefers-reduced-motion` (a still frame; only the text changes).
import { useEffect, useRef, useState } from 'react';
import { fmt, type Messages } from '../../lib/i18n/index.ts';
import { SLOW_AFTER_S, type ThinkingStep } from './assistantModel.ts';
import { CinemaMark } from './CinemaMark.tsx';
import { nextVerbIndex, pickAnimationForTurn, statusText, VERB_EVERY_MS } from './cinema.ts';

type Copy = Messages['assistant']['thinking'];

/** `N s` below a minute, `M min S s` from there. */
export function formatElapsed(copy: Copy, totalSeconds: number): string {
  const s = Math.max(0, Math.floor(totalSeconds));
  return s < 60
    ? fmt(copy.seconds, { s })
    : fmt(copy.minutes, { m: Math.floor(s / 60), s: s % 60 });
}

const elapsedSeconds = (startedAt: number) =>
  Math.max(0, Math.floor((performance.now() - startedAt) / 1000));

export function ThinkingIndicator({
  startedAt,
  steps,
  copy,
  live = null,
}: {
  /** `performance.now()` of the send. */
  startedAt: number;
  steps: ThinkingStep[];
  copy: Copy;
  /** A tool running right now («Usando: tides»): shown instead of the verb. */
  live?: string | null;
}) {
  const [seconds, setSeconds] = useState(() => elapsedSeconds(startedAt));
  const [animation] = useState(() => pickAnimationForTurn());
  const [verbIndex, setVerbIndex] = useState(() => nextVerbIndex(copy.verbs.length, null));
  const latest = steps.at(-1);
  const stepAt = useRef<{ key: string; at: number } | null>(null);
  const key = latest ? `${latest.id}:${latest.text}` : '';
  if (latest && stepAt.current?.key !== key) stepAt.current = { key, at: performance.now() };
  useEffect(() => {
    setSeconds(elapsedSeconds(startedAt));
    const id = setInterval(() => setSeconds(elapsedSeconds(startedAt)), 1000);
    return () => clearInterval(id);
  }, [startedAt]);
  useEffect(() => {
    const id = setInterval(
      () => setVerbIndex((previous) => nextVerbIndex(copy.verbs.length, previous)),
      VERB_EVERY_MS,
    );
    return () => clearInterval(id);
  }, [copy.verbs.length]);

  const status = statusText({
    live,
    step: latest && stepAt.current ? { text: latest.text, at: stepAt.current.at } : null,
    now: performance.now(),
    verb: copy.verbs[verbIndex] ?? copy.label,
  });

  return (
    <div data-testid="thinking" className="text-fg-muted text-sm">
      {/* Only this region is announced: the start and, once, the slow note. */}
      <div role="status" aria-live="polite">
        <p className="m-0 flex items-center gap-2">
          <CinemaMark animation={animation} />
          <span className="sr-only">{copy.label}</span>
          {/* A verb is decoration: only a real status is read out. */}
          <span aria-hidden={!status.real} data-real={status.real} data-testid="thinking-text">
            {status.text}
          </span>
          <span aria-hidden="true" className="data-mono">
            · {formatElapsed(copy, seconds)}
          </span>
        </p>
        {seconds >= SLOW_AFTER_S ? <p className="m-0 mt-1 text-xs">{copy.slow}</p> : null}
      </div>
      {steps.length > 0 ? (
        <ul className="m-0 mt-1 list-none space-y-0.5 p-0 text-xs">
          {steps.map((step) => (
            <li key={step.id} data-state={step.state}>
              <span aria-hidden="true">{step.state === 'done' ? '✓' : '●'}</span>{' '}
              <span className="sr-only">{step.state === 'done' ? copy.done : copy.active} </span>
              {step.text}
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}

/** "pensó 14 s", discreet under the reply. */
export function ThoughtFor({ copy, seconds }: { copy: Copy; seconds: number }) {
  return (
    <span className="data-mono text-fg-muted mt-1 block text-[0.625rem] uppercase tracking-[1.5px]">
      {fmt(copy.thought, { time: formatElapsed(copy, seconds) })}
    </span>
  );
}
