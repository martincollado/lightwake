// SPDX-License-Identifier: AGPL-3.0-or-later
// One message of the transcript. The user's: a bubble, with «editar y reenviar» on the last one.
// The assistant's: its tool calls as compact cards, the reply as formatted text, a note when the
// user stopped it, «pensó N s», the cost when the model is priced, and a quiet row of actions
// (copy; retry on the last answer). Withheld replies show nothing of themselves, tools included.
import { Check, Copy as CopyIcon, Pencil, RotateCw, TriangleAlert } from 'lucide-react';
import { type KeyboardEvent, useState } from 'react';
import { fmt, type Locale, type Messages } from '../../lib/i18n/index.ts';
import { MAX_TEXT_CHARS, type Message, type Specialist } from './assistantModel.ts';
import { assistant } from './assistantStore.ts';
import { codeRenderer, useCopied } from './CodeBlock.tsx';
import { formatCost } from './chatFormat.ts';
import { isSendKey } from './composer.ts';
import { DetailsMenu } from './DetailsMenu.tsx';
import { RatingNotes, RatingThumbs, useRating } from './FeedbackRow.tsx';
import { canRate } from './feedback.ts';
import { MaskedChip } from './MaskedChip.tsx';
import { renderRichText } from './richText.ts';
import { ThoughtFor } from './ThinkingIndicator.tsx';
import { ToolCallList, type ToolRow } from './ToolCallCard.tsx';

type Copy = Messages['assistant'];

const ACTION =
  'text-fg-muted hover:text-fg hover:bg-surface-2 focus-visible:ring-accent inline-flex h-7 items-center gap-1 rounded-sm px-1.5 whitespace-nowrap text-[0.6875rem] focus-visible:ring-2 focus-visible:outline-none disabled:pointer-events-none disabled:opacity-40';

export interface TurnControls {
  /** This is the last answer: it can be retried. */
  canRetry: boolean;
  /** This is the last user message: it can be edited. */
  canEdit: boolean;
  /** A change of this turn was applied, so it cannot be redone. */
  locked: boolean;
  /** A turn is running: nothing can be redone now. */
  busy: boolean;
  onRetry: () => void;
  onEdit: (text: string) => void;
}

/** A message the guardrail refused (or could not check): «No enviado», why, and what to do. */
function UnsentBubble({
  message,
  copy,
  quality,
  onRestore,
  onRetry,
}: {
  message: Message;
  copy: Copy;
  quality: Messages['quality'];
  onRestore: (text: string) => void;
  onRetry: (message: Message) => void;
}) {
  const t = quality.guardrail;
  const unsent = message.unsent;
  if (!unsent) return null;
  const blocked = unsent.kind === 'blocked';
  const why = !blocked
    ? t.failed
    : unsent.reason === 'secrets'
      ? t.blockedSecrets
      : unsent.reason === 'other'
        ? t.blockedOther
        : t.blockedUnknown;
  const hasText = message.text !== '';
  return (
    <div className="flex flex-col items-end gap-1.5">
      <div className="bg-surface-2 text-fg-muted max-w-[85%] rounded-lg px-3 py-2 text-sm [overflow-wrap:anywhere] whitespace-pre-wrap">
        <span className="sr-only">{copy.panel.you}: </span>
        {hasText ? message.text : null}
        <span className="data-mono block text-[0.625rem] uppercase tracking-[1.5px]">
          {t.notSent}
        </span>
      </div>
      <div
        role="alert"
        className="border-warn w-full space-y-2 rounded-md border px-3 py-2 text-xs"
      >
        <p className="m-0 flex items-start gap-2">
          <TriangleAlert aria-hidden="true" className="text-warn mt-0.5 size-3.5 shrink-0" />
          <span>{why}</span>
        </p>
        {blocked && hasText ? (
          <button
            type="button"
            onClick={() => {
              onRestore(message.text);
              assistant.forgetUnsentText(message.id);
            }}
            className="border-control-border hover:bg-surface-2 focus-visible:ring-accent inline-flex h-8 items-center gap-1.5 rounded-md border px-3 text-[0.8125rem] font-medium focus-visible:ring-2 focus-visible:outline-none"
          >
            <Pencil aria-hidden="true" className="size-3.5" />
            {t.edit}
          </button>
        ) : null}
        {!blocked ? (
          <button
            type="button"
            onClick={() => onRetry(message)}
            className="border-control-border hover:bg-surface-2 focus-visible:ring-accent inline-flex h-8 items-center gap-1.5 rounded-md border px-3 text-[0.8125rem] font-medium focus-visible:ring-2 focus-visible:outline-none"
          >
            <RotateCw aria-hidden="true" className="size-3.5" />
            {t.retry}
          </button>
        ) : null}
      </div>
    </div>
  );
}

function UserBubble({
  message,
  copy,
  controls,
}: {
  message: Message;
  copy: Copy;
  controls: TurnControls | null;
}) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(message.text);
  const t = copy.chat.actions;
  const editable = controls?.canEdit === true;

  if (editing && controls) {
    const tooLong = draft.length > MAX_TEXT_CHARS;
    const submit = () => {
      if (!draft.trim() || tooLong) return;
      setEditing(false);
      controls.onEdit(draft);
    };
    const onKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
      if (event.key === 'Escape') {
        event.stopPropagation();
        setEditing(false);
        setDraft(message.text);
      } else if (isSendKey(event.nativeEvent) && (event.metaKey || event.ctrlKey)) {
        event.preventDefault();
        submit();
      }
    };
    return (
      <div className="flex flex-col items-end gap-1.5">
        <textarea
          // biome-ignore lint/a11y/noAutofocus: the user just asked to edit this message
          autoFocus
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          onKeyDown={onKeyDown}
          aria-label={t.editLabel}
          rows={3}
          className="border-control-border bg-transparent text-fg focus-visible:ring-accent w-full resize-y rounded-md border p-2 text-sm focus-visible:ring-2 focus-visible:outline-none"
        />
        <div className="flex gap-1">
          <button type="button" onClick={() => setEditing(false)} className={ACTION}>
            {t.cancel}
          </button>
          <button
            type="button"
            onClick={submit}
            disabled={!draft.trim() || tooLong || controls.busy}
            className={ACTION}
          >
            {t.resend}
          </button>
        </div>
      </div>
    );
  }

  return (
    <div className="group flex flex-col items-end gap-0.5">
      <div className="bg-surface-2 max-w-[85%] rounded-lg px-3 py-2 text-sm [overflow-wrap:anywhere] whitespace-pre-wrap">
        <span className="sr-only">{copy.panel.you}: </span>
        {message.text}
      </div>
      {editable ? (
        <button
          type="button"
          onClick={() => {
            setDraft(message.text);
            setEditing(true);
          }}
          disabled={controls?.busy || controls?.locked}
          title={controls?.locked ? t.locked : t.edit}
          aria-label={controls?.locked ? `${t.edit}. ${t.locked}` : t.edit}
          className={ACTION}
        >
          <Pencil aria-hidden="true" className="size-3" />
          <span>{t.edit}</span>
        </button>
      ) : null}
    </div>
  );
}

function AssistantBody({
  message,
  copy,
  quality,
  specialist,
  locale,
  controls,
}: {
  message: Message;
  copy: Copy;
  quality: Messages['quality'];
  specialist: Specialist;
  locale: Locale;
  controls: TurnControls | null;
}) {
  const [copied, doCopy] = useCopied();
  const t = copy.chat.actions;
  const tools: ToolRow[] = (message.toolCalls ?? []).map((c) => ({
    id: c.id,
    kind: c.kind,
    summary: c.summary,
    args: c.args,
    output: c.output,
    state: 'done',
    ok: c.ok,
  }));
  const hasText = message.text.trim() !== '';
  // an answer that is already on the server (not the local echo of a message) can be rated
  const rateable = canRate(message);
  const rating = useRating(message.id, message.feedback ?? null);
  return (
    <div className="group/answer space-y-2 text-sm">
      <ToolCallList tools={tools} copy={copy.chat.tools} />
      {hasText
        ? renderRichText(message.text, {
            renderCode: codeRenderer(t),
            tableLabel: t.table,
            renderMask: (name, key) => <MaskedChip key={key} name={name} copy={quality.masked} />,
          })
        : null}
      {message.stopped ? (
        <p role="note" className="text-fg-muted m-0 flex items-center gap-1.5 text-xs">
          <span aria-hidden="true">■</span>
          {hasText ? copy.chat.stop.note : copy.chat.stop.noteEmpty}
        </p>
      ) : null}
      <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5">
        <div
          role="toolbar"
          aria-label={t.message}
          className="-ml-1.5 flex min-w-0 items-center gap-0.5"
        >
          {hasText ? (
            <button type="button" onClick={() => void doCopy(message.text)} className={ACTION}>
              {copied ? (
                <Check aria-hidden="true" className="size-3" />
              ) : (
                <CopyIcon aria-hidden="true" className="size-3" />
              )}
              <span>{copied ? t.copied : t.copy}</span>
            </button>
          ) : null}
          {controls?.canRetry ? (
            <button
              type="button"
              onClick={controls.onRetry}
              disabled={controls.busy || controls.locked}
              title={controls.locked ? t.locked : t.retry}
              aria-label={controls.locked ? `${t.retry}. ${t.locked}` : t.retry}
              className={ACTION}
            >
              <RotateCw aria-hidden="true" className="size-3" />
              <span>{t.retry}</span>
            </button>
          ) : null}
          {rateable ? <RatingThumbs rating={rating} copy={quality.feedback} /> : null}
        </div>
        {/* ml-auto: when the panel is narrow this wraps to its own line and stays on the right */}
        <div className="ml-auto flex items-center gap-3">
          {message.cost != null ? (
            <span className="data-mono text-fg-muted text-[0.625rem] uppercase tracking-[1.5px]">
              {fmt(t.cost, { cost: formatCost(message.cost, locale) })}
            </span>
          ) : null}
          {message.thoughtSeconds !== null ? (
            <ThoughtFor copy={copy.thinking} seconds={message.thoughtSeconds} />
          ) : null}
          {rateable ? (
            <DetailsMenu
              message={message}
              specialist={specialist}
              copy={quality.details}
              specialistName={copy.specialists[specialist]}
              locale={locale}
            />
          ) : null}
        </div>
      </div>
      {rateable ? <RatingNotes rating={rating} copy={quality.feedback} /> : null}
    </div>
  );
}

export function ChatMessage({
  message,
  copy,
  quality,
  specialist,
  locale,
  controls,
  onRestore,
  onRetry,
}: {
  message: Message;
  copy: Copy;
  quality: Messages['quality'];
  specialist: Specialist;
  locale: Locale;
  controls: TurnControls | null;
  /** «Editar el mensaje»: puts a refused message's text back in the box. */
  onRestore: (text: string) => void;
  /** «Reintentar» on a message the guardrail could not check. */
  onRetry: (message: Message) => void;
}) {
  if (message.role === 'user' && message.unsent) {
    return (
      <UnsentBubble
        message={message}
        copy={copy}
        quality={quality}
        onRestore={onRestore}
        onRetry={onRetry}
      />
    );
  }
  if (message.role === 'user') {
    return <UserBubble message={message} copy={copy} controls={controls} />;
  }
  if (message.withheld) {
    return (
      <div role="note" className="border-warn rounded-md border px-3 py-2 text-xs">
        <p className="text-warn data-mono m-0 uppercase tracking-[1.5px]">
          <span aria-hidden="true">▲</span> {copy.withheld.title}
        </p>
        <p className="text-fg-muted m-0 mt-1">{copy.withheld.body}</p>
      </div>
    );
  }
  return (
    <AssistantBody
      message={message}
      copy={copy}
      quality={quality}
      specialist={specialist}
      locale={locale}
      controls={controls}
    />
  );
}
