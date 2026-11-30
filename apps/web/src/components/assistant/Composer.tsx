// SPDX-License-Identifier: AGPL-3.0-or-later
// The composer of the panel: an auto-growing textarea (up to 40 % of the panel), Enter to send and
// Shift+Enter for a new line (⌘/Ctrl+Enter also sends), a `/` menu of commands for the specialist
// and an `@` menu that attaches context as removable chips. Both menus follow the combobox /
// listbox pattern (up/down/enter/tab/esc). The current-selection chip can be removed, which stops
// the selection from being sent. Stop replaces Send while a turn runs. Nothing here sends by
// itself: a command, a suggestion or a chip only fills the box.
import { ArrowUp, AtSign, Square, X } from 'lucide-react';
import {
  type KeyboardEvent,
  type RefObject,
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  useState,
} from 'react';
import { fmt, type Messages } from '../../lib/i18n/index.ts';
import { cn } from '../../lib/utils.ts';
import { Button } from '../ui/button.tsx';
import type { MentionSources } from './assistantClient.ts';
import { MAX_TEXT_CHARS, type Mention, type Specialist } from './assistantModel.ts';
import { assistant } from './assistantStore.ts';
import {
  addMention,
  buildMentionOptions,
  composerHeight,
  counterState,
  expandSlash,
  expandTypedSlash,
  filterMentions,
  filterSlash,
  isSendKey,
  type MentionOption,
  type MentionTrigger,
  menuKey,
  parseMentionTrigger,
  parseSlash,
  removeMention,
  removeMentionTrigger,
  type SlashItem,
  slashItems,
} from './composer.ts';

type Copy = Messages['assistant'];

export interface ComposerProps {
  copy: Copy;
  specialist: Specialist;
  draft: string;
  setDraft: (text: string) => void;
  chips: Mention[];
  setChips: (chips: Mention[]) => void;
  /** What the selection chip says; empty when nothing is selected or the chip was removed. */
  selectionLabels: string[];
  sources: MentionSources | null;
  /** The panel's height, to cap the box at 40 %. */
  panelHeight: () => number;
  inputRef: RefObject<HTMLTextAreaElement | null>;
  sendable: boolean;
  sending: boolean;
  stopping: boolean;
  usage: { used: number; cap: number } | null;
  onSend: (text: string, chips: Mention[]) => Promise<boolean>;
  onStop: () => void;
}

type Menu =
  | { kind: 'slash'; items: SlashItem[] }
  | { kind: 'mention'; items: MentionOption[]; trigger: MentionTrigger };

export function Composer(props: ComposerProps) {
  const { copy, specialist, draft, setDraft, chips, setChips, inputRef } = props;
  const t = copy.chat.composer;
  const name = copy.specialists[specialist];
  const listId = useId();
  const [caret, setCaret] = useState(0);
  const [active, setActive] = useState(0);
  const [dismissed, setDismissed] = useState<string | null>(null);
  const pendingCaret = useRef<number | null>(null);
  // The newest draft and chips, for the code that runs after an await.
  const latest = useRef({ draft, chips });
  latest.current = { draft, chips };

  const commands = slashItems(copy.chat.slash, specialist);
  const options = props.sources ? buildMentionOptions(props.sources) : [];
  const slash = parseSlash(draft);
  const trigger = slash ? null : parseMentionTrigger(draft, caret);
  const hidden = dismissed !== null && dismissed === draft;
  const menu: Menu | null = hidden
    ? null
    : slash
      ? { kind: 'slash', items: filterSlash(commands, slash.query) }
      : trigger
        ? { kind: 'mention', items: filterMentions(options, trigger.query), trigger }
        : null;
  const count = menu?.items.length ?? 0;
  const index = Math.min(active, Math.max(0, count - 1));
  const expanded = expandTypedSlash(draft, commands);
  const length = expanded.length;
  const state = counterState(length);
  const canSubmit =
    props.sendable && !props.sending && expanded.trim() !== '' && length <= MAX_TEXT_CHARS;

  // The `@` lists are read once, the first time they are wanted.
  const wantsMentions = trigger !== null;
  useEffect(() => {
    if (wantsMentions && !props.sources) void assistant.loadMentionSources();
  }, [wantsMentions, props.sources]);

  // The box grows with its text, up to 40 % of the panel, then scrolls.
  // biome-ignore lint/correctness/useExhaustiveDependencies: `draft` is what changes the height
  useLayoutEffect(() => {
    const el = inputRef.current;
    if (!el) return;
    el.style.height = 'auto';
    const next = composerHeight(el.scrollHeight, props.panelHeight());
    el.style.height = `${next}px`;
    el.style.overflowY = el.scrollHeight > next ? 'auto' : 'hidden';
  }, [draft, inputRef, props.panelHeight]);

  // A caret to restore after a menu choice rewrote the text.
  useLayoutEffect(() => {
    if (pendingCaret.current === null) return;
    const el = inputRef.current;
    const at = Math.min(pendingCaret.current, draft.length);
    pendingCaret.current = null;
    if (el) {
      el.focus();
      el.setSelectionRange(at, at);
      setCaret(at);
    }
  }, [draft, inputRef]);

  // After a turn ends the box gets the focus back (it was disabled while streaming).
  const wasSending = useRef(false);
  useEffect(() => {
    if (wasSending.current && !props.sending) inputRef.current?.focus();
    wasSending.current = props.sending;
  }, [props.sending, inputRef]);

  function choose(i: number) {
    if (!menu) return;
    if (menu.kind === 'slash') {
      const item = menu.items[i];
      if (!item) return;
      const rest = '';
      pendingCaret.current = expandSlash(item, rest).length;
      setDraft(expandSlash(item, rest));
    } else {
      const option = menu.items[i];
      if (!option) return;
      setChips(addMention(chips, option));
      const next = removeMentionTrigger(draft, menu.trigger);
      pendingCaret.current = next.caret;
      setDraft(next.text);
    }
    setActive(0);
  }

  async function submit() {
    if (!canSubmit) return;
    // The box empties at once, as in any chat; if the message is refused it comes back.
    const sentDraft = draft;
    const sentChips = chips;
    setDraft('');
    setChips([]);
    setDismissed(null);
    const ok = await props.onSend(expanded, sentChips);
    if (!ok) {
      if (latest.current.draft === '') setDraft(sentDraft);
      if (latest.current.chips.length === 0) setChips(sentChips);
    }
  }

  function onKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.nativeEvent.isComposing) return;
    if (menu) {
      const action = menuKey(event.key, index, count);
      if (action) {
        // The menu owns Enter, Tab, Esc and the arrows while it is open: Esc must not close the panel.
        event.preventDefault();
        event.stopPropagation();
        if (action.type === 'move') setActive(action.index);
        else if (action.type === 'accept') choose(index);
        else setDismissed(draft);
        return;
      }
    }
    if (isSendKey(event.nativeEvent)) {
      event.preventDefault();
      void submit();
    }
  }

  function insertAt() {
    const el = inputRef.current;
    const at = el?.selectionStart ?? draft.length;
    const before = draft.slice(0, at);
    const glue = before === '' || /\s$/.test(before) ? '' : ' ';
    pendingCaret.current = at + glue.length + 1;
    setDraft(`${before}${glue}@${draft.slice(at)}`);
    setDismissed(null);
  }

  const listbox = menu ? (
    <div
      id={listId}
      role="listbox"
      aria-label={menu.kind === 'slash' ? t.slashLabel : t.mentionsLabel}
      className="border-border bg-surface absolute right-0 bottom-full left-0 z-20 mb-1 max-h-56 list-none overflow-y-auto rounded-md border p-1 shadow-[0_20px_60px_rgb(0_0_0/0.5)]"
    >
      {count === 0 ? (
        <div role="presentation" className="text-fg-muted px-2 py-2 text-xs">
          {menu.kind === 'slash' ? copy.chat.slash.empty : t.noMatches}
        </div>
      ) : menu.kind === 'slash' ? (
        menu.items.map((item, i) => (
          <div
            key={item.id}
            id={`${listId}-${i}`}
            role="option"
            aria-selected={i === index}
            tabIndex={-1}
            onMouseDown={(e) => e.preventDefault()}
            onClick={() => choose(i)}
            onKeyDown={() => {}}
            className={cn(
              'flex cursor-pointer items-baseline gap-2 rounded-sm px-2 py-1.5 text-sm',
              i === index && 'bg-surface-2',
            )}
          >
            <span className="data-mono text-accent shrink-0 text-xs">/{item.command}</span>
            <span className="text-fg-muted min-w-0 truncate text-xs">{item.label}</span>
          </div>
        ))
      ) : (
        menu.items.map((option, i) => (
          <div
            key={`${option.kind}:${option.ref}`}
            id={`${listId}-${i}`}
            role="option"
            aria-selected={i === index}
            tabIndex={-1}
            onMouseDown={(e) => e.preventDefault()}
            onClick={() => choose(i)}
            onKeyDown={() => {}}
            className={cn(
              'flex cursor-pointer items-baseline gap-2 rounded-sm px-2 py-1.5 text-sm',
              i === index && 'bg-surface-2',
            )}
          >
            <span className="data-mono text-fg-muted shrink-0 text-[0.625rem] uppercase tracking-[1px]">
              {copy.chat.mentionKinds[option.kind]}
            </span>
            <span className="max-w-[55%] shrink-0 truncate">{option.label}</span>
            {option.hint ? (
              <span className="text-fg-muted min-w-0 flex-1 truncate text-xs">{option.hint}</span>
            ) : null}
          </div>
        ))
      )}
    </div>
  ) : null;

  const hasChips = chips.length > 0 || props.selectionLabels.length > 0;

  return (
    <div className="relative">
      {listbox}
      <div className="border-control-border focus-within:ring-accent rounded-md border p-2 focus-within:ring-2">
        {hasChips ? (
          <ul aria-label={t.attached} className="m-0 mb-1.5 flex list-none flex-wrap gap-1 p-0">
            {props.selectionLabels.length > 0 ? (
              <li className="bg-surface-2 data-mono inline-flex max-w-full items-center gap-1 rounded-sm py-0.5 pr-0.5 pl-2 text-[0.6875rem] uppercase">
                <span className="truncate">
                  {fmt(t.selection, { items: props.selectionLabels.join(', ') })}
                </span>
                <button
                  type="button"
                  aria-label={t.removeSelection}
                  onClick={() => assistant.muteSelection(true)}
                  className="text-fg-muted hover:text-fg focus-visible:ring-accent inline-flex size-5 shrink-0 items-center justify-center rounded-sm focus-visible:ring-2 focus-visible:outline-none"
                >
                  <X aria-hidden="true" className="size-3" />
                </button>
              </li>
            ) : null}
            {chips.map((chip) => (
              <li
                key={`${chip.kind}:${chip.ref}`}
                className="bg-accent-soft data-mono inline-flex max-w-full items-center gap-1 rounded-sm py-0.5 pr-0.5 pl-2 text-[0.6875rem]"
              >
                <span className="text-fg-muted uppercase">{copy.chat.mentionKinds[chip.kind]}</span>
                <span className="truncate">{chip.label}</span>
                <button
                  type="button"
                  aria-label={fmt(t.removeMention, { label: chip.label })}
                  onClick={() => setChips(removeMention(chips, chip))}
                  className="text-fg-muted hover:text-fg focus-visible:ring-accent inline-flex size-5 shrink-0 items-center justify-center rounded-sm focus-visible:ring-2 focus-visible:outline-none"
                >
                  <X aria-hidden="true" className="size-3" />
                </button>
              </li>
            ))}
          </ul>
        ) : null}
        <textarea
          ref={inputRef}
          value={draft}
          rows={1}
          disabled={!props.sendable || props.sending}
          onChange={(e) => {
            setDraft(e.target.value);
            setCaret(e.target.selectionStart);
            setActive(0);
          }}
          onSelect={(e) => setCaret(e.currentTarget.selectionStart)}
          onKeyDown={onKeyDown}
          role="combobox"
          aria-expanded={menu !== null}
          aria-haspopup="listbox"
          aria-controls={menu ? listId : undefined}
          aria-activedescendant={menu && count > 0 ? `${listId}-${index}` : undefined}
          aria-autocomplete="list"
          aria-label={fmt(t.label, { name })}
          aria-describedby={`${listId}-keys`}
          placeholder={fmt(copy.panel.placeholder, { name })}
          className="text-fg placeholder:text-fg-muted block w-full resize-none border-0 bg-transparent p-1 text-base leading-relaxed outline-none disabled:opacity-60 md:text-sm"
        />
        <span id={`${listId}-keys`} className="sr-only">
          {`${t.sendKeys}. ${t.slashHint}. ${t.attach}.`}
        </span>
        <div className="mt-1 flex items-center justify-between gap-2">
          <div className="flex min-w-0 flex-wrap items-center gap-x-1">
            <button
              type="button"
              onClick={insertAt}
              disabled={!props.sendable || props.sending}
              aria-label={t.attach}
              title={t.attach}
              className="text-fg-muted hover:text-fg hover:bg-surface-2 focus-visible:ring-accent inline-flex size-8 shrink-0 items-center justify-center rounded-sm focus-visible:ring-2 focus-visible:outline-none disabled:opacity-40"
            >
              <AtSign aria-hidden="true" className="size-4" />
            </button>
            <span
              role="status"
              className={cn(
                'data-mono text-[0.625rem] tracking-[1px]',
                state === 'ok' && 'text-fg-muted',
                state === 'near' && 'text-warn',
                state === 'over' && 'text-destructive',
              )}
            >
              <span aria-hidden="true">{fmt(t.counter, { n: length, max: MAX_TEXT_CHARS })}</span>
              {/* Spoken only when it turns to a warning or an error, not on every key. */}
              <span className="sr-only">
                {state === 'ok' ? '' : fmt(t.counterLabel, { n: length, max: MAX_TEXT_CHARS })}
              </span>
            </span>
            <span className="data-mono text-fg-muted text-[0.625rem] uppercase tracking-[1.5px]">
              {props.usage ? ` · ${fmt(copy.panel.usage, props.usage)}` : ''}
            </span>
          </div>
          {props.sending ? (
            <Button
              type="button"
              variant="outline"
              size="sm"
              disabled={props.stopping}
              onClick={props.onStop}
              aria-label={props.stopping ? copy.chat.stop.stopping : copy.chat.stop.button}
              className="data-mono text-[0.625rem] uppercase tracking-[1.5px]"
            >
              <Square aria-hidden="true" className="size-3 fill-current" />
              {props.stopping ? copy.chat.stop.stopping : copy.chat.stop.button}
            </Button>
          ) : (
            <Button
              type="button"
              variant="ghost"
              size="sm"
              disabled={!canSubmit}
              onClick={() => void submit()}
              aria-label={copy.panel.send}
              className="data-mono text-[0.625rem] uppercase tracking-[1.5px]"
            >
              <ArrowUp aria-hidden="true" className="size-3.5" />
              {copy.panel.send}
            </Button>
          )}
        </div>
      </div>
    </div>
  );
}
