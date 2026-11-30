// SPDX-License-Identifier: AGPL-3.0-or-later
// What the transcript shows before the first message: who answers, what it does, and a few
// suggested questions for this specialist and this screen. A suggestion only fills the composer
// (a click on it does not spend a message): sending stays a decision.
import { fmt, type Messages } from '../../lib/i18n/index.ts';
import type { Screen, Specialist } from './assistantModel.ts';

type Copy = Messages['assistant'];

/** The suggestions: the one of the screen first, then those of the specialist. */
export function suggestionsFor(copy: Copy, specialist: Specialist, screen: Screen): string[] {
  return [copy.chat.empty.screen[screen], ...copy.chat.empty.specialist[specialist]];
}

export function EmptyState({
  copy,
  specialist,
  screen,
  disabled,
  onPick,
}: {
  copy: Copy;
  specialist: Specialist;
  screen: Screen;
  /** The assistant cannot take messages (no key, cap...): suggestions are not offered. */
  disabled: boolean;
  onPick: (text: string) => void;
}) {
  const name = copy.specialists[specialist];
  return (
    <section aria-label={copy.panel.conversation} className="space-y-4 py-4">
      <div className="space-y-1">
        <p className="font-display m-0 text-base">
          <span aria-hidden="true" className="text-accent">
            ◆
          </span>{' '}
          {fmt(copy.chat.empty.title, { name })}
        </p>
        <p className="text-fg-muted m-0 text-sm">{copy.chat.empty.body}</p>
      </div>
      {disabled ? null : (
        <div className="space-y-2">
          <p className="label-mono m-0 text-[0.6875rem]">{`// ${copy.chat.empty.suggestions}`}</p>
          <ul className="m-0 flex list-none flex-col gap-1.5 p-0">
            {suggestionsFor(copy, specialist, screen).map((text) => (
              <li key={text}>
                <button
                  type="button"
                  onClick={() => onPick(text)}
                  className="border-border hover:bg-surface-2 focus-visible:ring-accent w-full rounded-md border px-3 py-2 text-left text-sm focus-visible:ring-2 focus-visible:outline-none"
                >
                  {text}
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}
