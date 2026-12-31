// SPDX-License-Identifier: AGPL-3.0-or-later
// The assistant panel (DESIGN §6b, ADR-025 §1), as a chat. From 1024 px it is a column on the right
// that the page reflows around: 400 px by default, resizable by its left edge (pointer or keyboard
// separator, 320 px to 60 % of the viewport), remembered, with a wide/narrow toggle. Below 1024 px
// it is a bottom sheet over a scrim with a focus trap and Esc to close. Top to bottom: header
// (specialist, chat title, actions), `// Qué miro`, `// Hallazgos` (collapsible), `// Propuestas`,
// the transcript (tool cards, formatted replies, live progress) and the composer. Closed, it
// renders nothing and takes no space. All its actions are secondary. The page learns the width
// from `--assistant-width` on <html> (and from the store, for the canvas).
import { ChevronRight } from 'lucide-react';
import { type KeyboardEvent, useEffect, useRef, useState } from 'react';
import { fmt, type Locale, type Messages, plural } from '../../lib/i18n/index.ts';
import { cn } from '../../lib/utils.ts';
import { useLiveRefresh } from '../live/useLive.ts';
import { sortFindings } from './anchors.ts';
import {
  type AssistantStatus,
  canSend,
  type EntityRef,
  entityKey,
  type Finding,
  formatFigure,
  hasFootnote,
  lastTurn,
  type Mention,
  type Message,
  turnHasApplied,
} from './assistantModel.ts';
import {
  assistant,
  cardKey,
  dockedWidthOf,
  findingsOf,
  panelWidthOf,
  specialistOf,
  statusOf,
} from './assistantStore.ts';
import { ChatMessage, type TurnControls } from './ChatMessage.tsx';
import { codeRenderer } from './CodeBlock.tsx';
import { Composer } from './Composer.tsx';
import { EmptyState } from './EmptyState.tsx';
import { MaskedChip } from './MaskedChip.tsx';
import { PanelHeader } from './PanelHeader.tsx';
import { PanelResizer } from './PanelResizer.tsx';
import { ProposalCard } from './ProposalCards.tsx';
import { isOverlay, isWide } from './panelWidth.ts';
import { renderRichText } from './richText.ts';
import { ThinkingIndicator } from './ThinkingIndicator.tsx';
import { ThreadHistory } from './ThreadHistory.tsx';
import { ToolCallList } from './ToolCallCard.tsx';
import { useAssistant } from './useAssistant.ts';

type Copy = Messages['assistant'];

const STATUS_BODY: Partial<Record<AssistantStatus, keyof Copy['panel']>> = {
  no_key: 'noKeyBody',
  cap: 'capBody',
  offline: 'offlineBody',
  off: 'offBody',
  unpriced: 'unpricedBody',
};

const FOCUSABLE =
  'a[href],button:not(:disabled),textarea:not(:disabled),input:not(:disabled),select:not(:disabled),[tabindex]:not([tabindex="-1"])';

function SectionLabel({ children, count }: { children: string; count?: number }) {
  return (
    <span className="label-mono m-0 text-[0.6875rem] font-normal">
      {'// '}
      {children}
      {count !== undefined ? ` · ${count}` : ''}
    </span>
  );
}

function FindingRow({
  finding,
  copy,
  locale,
  focused,
}: {
  finding: Finding;
  copy: Copy;
  locale: Locale;
  focused: boolean;
}) {
  const ref = useRef<HTMLLIElement>(null);
  useEffect(() => {
    if (focused) ref.current?.scrollIntoView?.({ block: 'nearest' });
  }, [focused]);
  const warning = finding.severity === 'warning';
  const body = (
    <>
      <span
        aria-hidden="true"
        className={cn('mt-0.5 shrink-0', warning ? 'text-warn' : 'text-fg-muted')}
      >
        {warning ? '▲' : '◇'}
      </span>
      <span className="min-w-0">
        <span className="block text-sm font-medium [overflow-wrap:anywhere]">{finding.title}</span>
        {finding.figure ? (
          <span className="text-fg-muted block text-xs [overflow-wrap:anywhere]">
            {formatFigure(finding.figure, locale, copy.units)}
          </span>
        ) : null}
        <span className="data-mono text-fg-muted mt-0.5 block text-[0.625rem] uppercase tracking-[0.5px] [overflow-wrap:anywhere]">
          {fmt(copy.panel.source, { source: finding.source })}
        </span>
      </span>
    </>
  );
  const entity = finding.entity;
  return (
    <li ref={ref} className={cn('rounded-md', focused && 'bg-accent-soft/50 ring-accent ring-1')}>
      {entity ? (
        <button
          type="button"
          onClick={() => assistant.select(entity)}
          aria-label={fmt(copy.panel.selectEntity, { title: finding.title })}
          className="hover:bg-surface-2 focus-visible:ring-accent flex w-full gap-2 rounded-md p-2 text-left focus-visible:ring-2 focus-visible:outline-none"
        >
          {body}
        </button>
      ) : (
        <div className="flex gap-2 p-2">{body}</div>
      )}
    </li>
  );
}

function chipLabel(ref: EntityRef): string {
  return ref.code ?? ref.name ?? entityKey(ref) ?? ref.kind;
}

export default function AssistantPanel({
  copy,
  quality,
  locale,
}: {
  copy: Copy;
  quality: Messages['quality'];
  locale: Locale;
}) {
  const state = useAssistant();
  const [draft, setDraft] = useState('');
  const [chips, setChips] = useState<Mention[]>([]);
  const panelRef = useRef<HTMLElement>(null);
  const scrollRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const stick = useRef(true);

  const specialist = specialistOf(state);
  const name = copy.specialists[specialist];
  const status = statusOf(state)?.status;
  const sendable = canSend(status) && state.project !== null;
  const docked = dockedWidthOf(state);
  const overlay = isOverlay(state.viewport);
  const width = panelWidthOf(state);

  // A permit asked for, a site placed: the notices follow, without reloading the page.
  useLiveRefresh(state.project, ['findings'], () => void assistant.recheck(), 800);

  // The saved width and findings fold, and the window size (the width is re-clamped on resize).
  useEffect(() => {
    assistant.restoreLayout(window.innerWidth);
    const onResize = () => assistant.setViewport(window.innerWidth);
    window.addEventListener('resize', onResize);
    return () => window.removeEventListener('resize', onResize);
  }, []);

  // The page reads how much room the panel takes (0 when closed or floating over the page).
  useEffect(() => {
    const root = document.documentElement;
    root.style.setProperty('--assistant-width', `${docked}px`);
    root.dataset.assistantDocked = docked > 0 ? 'true' : 'false';
    return () => {
      root.style.removeProperty('--assistant-width');
      delete root.dataset.assistantDocked;
    };
  }, [docked]);

  // As an overlay it is a dialog: the focus goes in and comes back to where it was.
  const modal = state.open && overlay;
  useEffect(() => {
    if (!modal) return;
    const previous = document.activeElement as HTMLElement | null;
    panelRef.current?.focus();
    return () => {
      previous?.focus?.();
    };
  }, [modal]);

  // While an answer is produced (and the moment it lands) keep it in view, unless the user
  // scrolled up. Never on a thread that merely loads: a pill click opens the panel on a finding,
  // and a late thread must not scroll that away. Opening another chat from the history is the
  // one load that goes to the end.
  const wasSending = useRef(false);
  // biome-ignore lint/correctness/useExhaustiveDependencies: these are the scroll triggers
  useEffect(() => {
    const live = state.sending || wasSending.current;
    wasSending.current = state.sending;
    if (!live || !stick.current) return;
    const el = scrollRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [
    state.liveText,
    state.steps.length,
    state.liveTools.length,
    state.sending,
    state.thread.length,
  ]);
  const chatKey = state.focusedFinding === null ? state.threadId : null;
  useEffect(() => {
    if (chatKey === null) return;
    stick.current = true;
    const el = scrollRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [chatKey]);

  if (!state.open) return null;

  const findings = sortFindings(findingsOf(state));
  const cards = state.thread.flatMap((m) =>
    m.role === 'assistant' && !m.withheld ? m.cards.map((card) => ({ messageId: m.id, card })) : [],
  );
  const subtitle =
    state.selection.length > 0
      ? fmt(copy.panel.lookingAt, {
          screen: copy.screens[state.screen],
          selection: plural(locale, copy.panel.selected, state.selection.length),
        })
      : fmt(copy.panel.lookingAtScreen, { screen: copy.screens[state.screen] });
  const bodyKey = status ? STATUS_BODY[status] : undefined;
  const usage = statusOf(state)?.usage ?? null;
  const turn = lastTurn(state.thread);
  const locked = turnHasApplied(turn, state.thread);
  const controlsFor = (index: number): TurnControls | null => {
    if (!turn) return null;
    const message = state.thread[index];
    const isUser = index === turn.userIndex;
    const isAnswer = message !== undefined && message === turn.answer;
    if (!isUser && !isAnswer) return null;
    return {
      canEdit: isUser && sendable,
      canRetry: isAnswer && sendable,
      locked,
      busy: state.sending,
      onRetry: () => void assistant.retry(),
      onEdit: (text) => void assistant.editLast(text),
    };
  };
  const runningTool = state.liveTools.findLast((t) => t.state === 'running');
  const showEmpty = state.thread.length === 0 && !state.sending;

  const onKeyDown = (event: KeyboardEvent<HTMLElement>) => {
    // Portals (the dialogs, the menus) bubble through React: only keys from inside the panel count.
    if (!event.currentTarget.contains(event.target as Node)) return;
    if (event.key === 'Escape' && !event.defaultPrevented) {
      if (state.historyOpen) assistant.setHistoryOpen(false);
      else assistant.setOpen(false);
      return;
    }
    if (event.key === 'Tab' && overlay) {
      const items = [...event.currentTarget.querySelectorAll<HTMLElement>(FOCUSABLE)].filter(
        (el) => el.getAttribute('role') !== 'separator',
      );
      const first = items[0];
      const last = items[items.length - 1];
      if (!first || !last) return;
      const at = document.activeElement;
      if (event.shiftKey && (at === first || at === event.currentTarget)) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && at === last) {
        event.preventDefault();
        first.focus();
      }
    }
  };

  async function send(text: string, attached: Mention[]) {
    stick.current = true;
    return assistant.send(text, { mentions: attached });
  }

  function retryUnsent(message: Message) {
    stick.current = true;
    void assistant.retryUnsent(message.id);
  }

  function fill(text: string) {
    setDraft(text);
    inputRef.current?.focus();
  }

  return (
    <>
      {overlay ? (
        // The scrim is a mouse convenience; Esc and the close button are the keyboard ways out.
        <div
          aria-hidden="true"
          data-testid="assistant-scrim"
          className="fixed inset-0 z-40 bg-(--overlay)"
          onClick={() => assistant.setOpen(false)}
        />
      ) : null}
      <aside
        ref={panelRef}
        tabIndex={-1}
        role={overlay ? 'dialog' : 'complementary'}
        {...(overlay ? { 'aria-modal': true } : {})}
        aria-label={copy.panel.label}
        data-testid="assistant-panel"
        data-overlay={overlay ? 'true' : 'false'}
        onKeyDown={onKeyDown}
        style={overlay ? undefined : { width }}
        className={cn(
          'border-border bg-surface z-50 flex flex-col outline-none',
          overlay
            ? 'fixed inset-x-0 bottom-0 h-dvh border-t shadow-lg sm:h-[92dvh] sm:rounded-t-lg'
            : 'sticky top-0 h-dvh shrink-0 border-l',
        )}
      >
        {overlay ? null : (
          <PanelResizer width={width} viewport={state.viewport} copy={copy.chat.width} />
        )}
        <PanelHeader
          copy={copy}
          specialist={specialist}
          status={status}
          title={state.threadTitle}
          subtitle={subtitle}
          wide={isWide(width, state.viewport)}
          busy={state.sending}
          historyOpen={state.historyOpen}
          canStartChat={state.project !== null && status !== undefined && status !== 'off'}
          showWideToggle={!overlay}
        />

        <div
          ref={scrollRef}
          onScroll={(e) => {
            const el = e.currentTarget;
            stick.current = el.scrollHeight - el.scrollTop - el.clientHeight < 80;
          }}
          className="min-h-0 flex-1 space-y-5 overflow-y-auto px-4 py-4"
        >
          {state.historyOpen ? (
            <ThreadHistory
              threads={state.threads}
              loaded={state.threadsLoaded}
              currentId={state.threadId}
              specialistName={name}
              copy={copy}
              locale={locale}
            />
          ) : (
            <>
              <section aria-label={copy.panel.looking} className="space-y-2">
                <h3 className="m-0">
                  <SectionLabel>{copy.panel.looking}</SectionLabel>
                </h3>
                {state.selection.length > 0 ? (
                  <ul className="m-0 flex list-none flex-wrap gap-1.5 p-0">
                    {state.selection.map((ref) => (
                      <li
                        key={entityKey(ref) ?? ref.kind}
                        className="data-mono bg-surface-2 rounded-sm px-2 py-0.5 text-[0.6875rem] uppercase"
                      >
                        {chipLabel(ref)}
                      </li>
                    ))}
                  </ul>
                ) : (
                  <p className="text-fg-muted m-0 text-xs">{copy.panel.noContext}</p>
                )}
              </section>

              {state.project === null ? (
                <p className="text-fg-muted m-0 text-sm">{copy.panel.noProject}</p>
              ) : (
                <section aria-label={copy.panel.findings} className="space-y-2">
                  <h3 className="m-0">
                    <button
                      type="button"
                      aria-expanded={state.findingsOpen}
                      aria-label={`${copy.panel.findings}: ${state.findingsOpen ? copy.chat.findingsToggle.hide : copy.chat.findingsToggle.show}`}
                      onClick={() => assistant.setFindingsOpen(!state.findingsOpen)}
                      className="focus-visible:ring-accent -ml-1 inline-flex items-center gap-1 rounded-sm px-1 focus-visible:ring-2 focus-visible:outline-none"
                    >
                      <ChevronRight
                        aria-hidden="true"
                        className={cn(
                          'text-fg-muted size-3.5 transition-transform',
                          state.findingsOpen && 'rotate-90',
                        )}
                      />
                      <SectionLabel count={findings.length}>{copy.panel.findings}</SectionLabel>
                    </button>
                  </h3>
                  {state.findingsOpen ? (
                    findings.length === 0 ? (
                      <p className="text-fg-muted m-0 text-xs">{copy.panel.noFindings}</p>
                    ) : (
                      <ul className="m-0 list-none space-y-1 p-0">
                        {findings.map((finding) => (
                          <FindingRow
                            key={finding.id}
                            finding={finding}
                            copy={copy}
                            locale={locale}
                            focused={state.focusedFinding === finding.id}
                          />
                        ))}
                      </ul>
                    )
                  ) : null}
                </section>
              )}

              {cards.length > 0 ? (
                <section aria-label={copy.panel.proposals} className="space-y-2">
                  <h3 className="m-0">
                    <SectionLabel count={cards.length}>{copy.panel.proposals}</SectionLabel>
                  </h3>
                  <ul className="m-0 list-none space-y-2 p-0">
                    {cards.map(({ messageId, card }) => (
                      <ProposalCard
                        key={cardKey(messageId, card.index)}
                        card={card}
                        copy={copy.card}
                        locale={locale}
                        busy={state.busyCards.includes(cardKey(messageId, card.index))}
                        onAction={(action) => void assistant.decide(messageId, card.index, action)}
                      />
                    ))}
                  </ul>
                </section>
              ) : null}

              {showEmpty ? (
                <EmptyState
                  copy={copy}
                  specialist={specialist}
                  screen={state.screen}
                  disabled={!sendable || state.project === null}
                  onPick={fill}
                />
              ) : (
                <section aria-label={copy.panel.conversation} className="space-y-3">
                  <div
                    role="log"
                    aria-live="polite"
                    aria-relevant="additions"
                    className="space-y-3"
                  >
                    {state.thread.map((message, index) => (
                      <ChatMessage
                        key={message.id}
                        message={message}
                        copy={copy}
                        quality={quality}
                        specialist={specialist}
                        locale={locale}
                        controls={controlsFor(index)}
                        onRestore={fill}
                        onRetry={retryUnsent}
                      />
                    ))}
                  </div>
                  {state.sending && state.startedAt !== null ? (
                    <div className="space-y-2">
                      <ThinkingIndicator
                        startedAt={state.startedAt}
                        steps={state.steps}
                        copy={copy.thinking}
                        live={
                          runningTool
                            ? fmt(copy.chat.tools.using, { summary: runningTool.summary })
                            : null
                        }
                      />
                      <ToolCallList
                        copy={copy.chat.tools}
                        tools={state.liveTools.map((t) => ({
                          id: t.id,
                          kind: t.kind,
                          summary: t.summary,
                          args: t.args,
                          state: t.state,
                          ok: t.ok !== false,
                        }))}
                      />
                      {state.liveText ? (
                        <div className="text-sm" data-testid="live-bubble">
                          {renderRichText(state.liveText, {
                            renderCode: codeRenderer(copy.chat.actions),
                            tableLabel: copy.chat.actions.table,
                            renderMask: (name, key) => (
                              <MaskedChip key={key} name={name} copy={quality.masked} />
                            ),
                          })}
                        </div>
                      ) : null}
                    </div>
                  ) : null}
                </section>
              )}
            </>
          )}
        </div>

        <footer className="border-border space-y-2 border-t px-4 py-3">
          {state.error ? (
            <p role="alert" className="text-destructive m-0 text-xs">
              {copy.errors[state.error]}
            </p>
          ) : null}
          {bodyKey ? (
            <p className="text-fg-muted m-0 text-xs">
              {copy.panel[bodyKey] as string}
              {status === 'no_key' || status === 'unpriced' ? (
                <>
                  {' '}
                  <a href="/ajustes" className="text-accent hover:underline">
                    {copy.panel.settingsLink}
                  </a>
                </>
              ) : null}
            </p>
          ) : null}
          {hasFootnote(specialist) ? (
            <p className="text-fg-muted m-0 text-[0.6875rem]">{copy.panel.footnote}</p>
          ) : null}
          <Composer
            copy={copy}
            specialist={specialist}
            draft={draft}
            setDraft={setDraft}
            chips={chips}
            setChips={setChips}
            selectionLabels={state.selectionMuted ? [] : state.selection.map(chipLabel)}
            sources={state.mentionSources}
            panelHeight={() => panelRef.current?.clientHeight ?? 600}
            inputRef={inputRef}
            sendable={sendable}
            sending={state.sending}
            stopping={state.stopping}
            usage={usage}
            onSend={send}
            onStop={() => assistant.stop()}
          />
        </footer>
      </aside>
    </>
  );
}
