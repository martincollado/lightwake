// SPDX-License-Identifier: AGPL-3.0-or-later
// The assistant badge in the top bar of every page (DESIGN §6b): the specialist and its state,
// e.g. `◆ Director · ▲ 2 avisos · ◆ 1 propuesta`. A button that opens and closes the panel
// (`aria-pressed`, `aria-keyshortcuts="A"`). Every state carries glyph and text, never colour alone.
// This island is also where each page declares its screen context to the shared store and where
// the global key `A` is attached, because it is on every page.
import { useEffect } from 'react';
import { fmt, type Locale, type Messages } from '../../lib/i18n/index.ts';
import { cn } from '../../lib/utils.ts';
import {
  badgeModel,
  type EntityRef,
  type Screen,
  specialistForScreen,
  type Tone,
} from './assistantModel.ts';
import { assistant } from './assistantStore.ts';
import { useAssistant } from './useAssistant.ts';

export const TONE_CLASS: Record<Tone, string> = {
  warn: 'text-warn',
  muted: 'text-fg-muted',
  accent: 'text-accent',
};

interface Props {
  screen: Screen;
  /** The project slug, or null on pages without one (projects, settings). */
  project: string | null;
  selection?: EntityRef[];
  locale: Locale;
  copy: Messages['assistant'];
  /** Floating chrome over the canvas: below `xl` (tablet, DESIGN.md §6) the badge shrinks to its glyph. */
  compact?: boolean;
}

export default function AssistantBadge({
  screen,
  project,
  selection,
  locale,
  copy,
  compact = false,
}: Props) {
  const state = useAssistant();

  // Declared on mount and whenever the page's context changes. `selection` is compared by value.
  const selectionKey = JSON.stringify(selection ?? null);
  // biome-ignore lint/correctness/useExhaustiveDependencies: `selectionKey` stands for `selection`
  useEffect(() => {
    assistant.setContext({ screen, project, locale, ...(selection ? { selection } : {}) });
  }, [screen, project, locale, selectionKey]);

  useEffect(() => {
    assistant.restoreOpen();
    return assistant.attachDom(window);
  }, []);

  const specialist = state.status?.specialist ?? specialistForScreen(screen);
  const model = badgeModel(state.status, specialist, copy, locale);
  const summary = model.segments.map((s) => s.text).join(', ');

  return (
    <button
      type="button"
      data-testid="assistant-badge"
      onClick={assistant.toggle}
      aria-pressed={state.open}
      aria-keyshortcuts="A"
      aria-label={`${fmt(copy.badge.label, { name: model.name, status: summary })}. ${
        state.open ? copy.badge.close : copy.badge.open
      }`}
      title={state.open ? copy.badge.close : copy.badge.open}
      className={cn(
        'border-control-border bg-surface hover:bg-surface-2 inline-flex min-h-10 max-w-full flex-wrap items-center gap-x-2 gap-y-0.5 rounded-3xl border px-3 py-1 text-left text-xs transition-colors',
        compact && 'tight:px-2.5',
        state.open && 'border-accent bg-accent-soft',
      )}
    >
      <span className="text-accent text-sm font-medium">
        <span aria-hidden="true">◆</span>
        <span data-badge-name className={cn(compact && 'tight:sr-only')}>
          {' '}
          {model.name}
        </span>
      </span>
      {model.segments.map((segment, index) => {
        // «2 avisos» -> the number stays in the compact top bar, the words go (global.css `.topbar-status`)
        const counted = /^(\d+)\s+(.+)$/.exec(segment.text);
        return (
          <span
            key={`${segment.glyph}${segment.text}`}
            data-badge-segment
            className={cn(
              'items-center gap-2 whitespace-nowrap',
              compact
                ? 'inline-flex tight:hidden'
                : index < 2
                  ? 'inline-flex'
                  : 'hidden sm:inline-flex',
            )}
          >
            <span aria-hidden="true" className="text-fg-muted" data-badge-dot>
              ·
            </span>
            <span
              className={cn('data-mono inline-flex items-center gap-1', TONE_CLASS[segment.tone])}
            >
              <span aria-hidden="true">{segment.glyph}</span>
              {counted ? (
                <span>
                  {counted[1]}
                  <span data-badge-rest> {counted[2]}</span>
                </span>
              ) : (
                <span data-badge-rest>{segment.text}</span>
              )}
            </span>
          </span>
        );
      })}
      <kbd
        data-badge-kbd
        className="border-control-border bg-surface-2 data-mono hidden h-5 min-w-5 items-center justify-center rounded-sm border px-1 text-[0.625rem] sm:inline-flex"
      >
        A
      </kbd>
    </button>
  );
}
