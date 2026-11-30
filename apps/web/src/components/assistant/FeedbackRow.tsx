// SPDX-License-Identifier: AGPL-3.0-or-later
// The thumbs under an assistant answer (Pen E92a, E92b, M92a). On a desktop they show on hover and
// with the focus inside, but the row always keeps its room so the text does not jump; on a touch
// screen (`hover: none`) they are always there. The chosen thumb is marked by border, fill AND a
// word, never by colour alone. A down thumb opens an optional «what was missing?» note. States:
// saving, thanks, error (with «Reintentar»), already rated (it comes back with the thread) and
// offline. Pressing the marked thumb takes the rating back.
import { ThumbsDown, ThumbsUp } from 'lucide-react';
import { useEffect, useId, useRef, useState } from 'react';
import { fmt, type Messages } from '../../lib/i18n/index.ts';
import { cn } from '../../lib/utils.ts';
import { Button } from '../ui/button.tsx';
import type { Feedback } from './assistantModel.ts';
import { assistant } from './assistantStore.ts';
import {
  cleanNote,
  FEEDBACK_NOTE_MAX,
  IDLE,
  markedThumb,
  pressAction,
  type RateState,
  wantsNote,
} from './feedback.ts';

type Copy = Messages['quality']['feedback'];

/** `navigator.onLine`, kept current. Assumed online until the browser says otherwise. */
export function useOnline(): boolean {
  const [online, setOnline] = useState(true);
  useEffect(() => {
    const sync = () => setOnline(navigator.onLine);
    sync();
    window.addEventListener('online', sync);
    window.addEventListener('offline', sync);
    return () => {
      window.removeEventListener('online', sync);
      window.removeEventListener('offline', sync);
    };
  }, []);
  return online;
}

const THUMB =
  'text-fg-muted hover:text-fg hover:bg-surface-2 focus-visible:ring-accent inline-flex h-7 items-center gap-1 whitespace-nowrap rounded-sm border border-transparent px-1.5 text-[0.6875rem] focus-visible:ring-2 focus-visible:outline-none disabled:pointer-events-none disabled:opacity-50';
const MARKED = 'border-accent bg-accent-soft text-fg';

/** Everything the thumbs and the note under them need, kept in one place: the toolbar shows the
 * thumbs, the note and the error go full width under it. */
export function useRating(messageId: string, feedback: Feedback | null) {
  const online = useOnline();
  const [state, setState] = useState<RateState>(IDLE);
  const [noteOpen, setNoteOpen] = useState(false);
  const [note, setNote] = useState('');
  const retryRef = useRef<(() => void) | null>(null);
  const thanksTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  useEffect(
    () => () => {
      if (thanksTimer.current) clearTimeout(thanksTimer.current);
    },
    [],
  );

  const failure = (score: 0 | 1 | null, again: () => void) => {
    retryRef.current = again;
    setState({ kind: 'error', score, comment: null });
  };

  /** A new action starts: a «thanks» still counting down must not wipe what comes next. */
  const stopThanks = () => {
    if (thanksTimer.current) clearTimeout(thanksTimer.current);
    thanksTimer.current = null;
  };

  const rate = async (score: 0 | 1, comment: string | null) => {
    stopThanks();
    setState({ kind: 'saving', score });
    const result = await assistant.rate(messageId, score, comment);
    if (!result.ok) {
      failure(score, () => void rate(score, comment));
      return false;
    }
    setState(IDLE);
    return true;
  };

  const clear = async () => {
    stopThanks();
    setState({ kind: 'saving', score: feedback?.score ?? 1 });
    const result = await assistant.unrate(messageId);
    if (!result.ok) return failure(null, () => void clear());
    setState(IDLE);
    setNoteOpen(false);
    setNote('');
  };

  const press = async (thumb: 0 | 1) => {
    const action = pressAction(feedback, thumb);
    if (action.type === 'clear') return clear();
    const ok = await rate(action.score, null);
    if (ok) {
      setNote('');
      setNoteOpen(action.score === 0);
    }
  };

  const sendNote = async () => {
    const text = cleanNote(note);
    if (text === null) return setNoteOpen(false);
    if (await rate(0, text)) {
      setNoteOpen(false);
      setState({ kind: 'thanks' });
      // back to rest only if it is still showing «thanks»
      thanksTimer.current = setTimeout(
        () => setState((now) => (now.kind === 'thanks' ? IDLE : now)),
        3000,
      );
    }
  };

  return {
    feedback,
    online,
    state,
    note,
    setNote,
    closeNote: () => setNoteOpen(false),
    press,
    sendNote,
    retry: () => retryRef.current?.(),
    marked: markedThumb(feedback, state),
    showNote: wantsNote(feedback, state, noteOpen),
  };
}

export type Rating = ReturnType<typeof useRating>;

/** The thumbs (and the word of the one that is marked). Lives inside the message's toolbar. */
export function RatingThumbs({ rating, copy }: { rating: Rating; copy: Copy }) {
  const { marked, state, online } = rating;
  const busy = state.kind === 'saving';
  const thumbs = [
    { score: 1 as const, label: copy.up, Icon: ThumbsUp },
    { score: 0 as const, label: copy.down, Icon: ThumbsDown },
  ];
  // visible while there is something to read or do: a rating, a state, an open note
  const pinned = marked !== null || state.kind !== 'idle' || rating.showNote;
  return (
    <>
      {/* biome-ignore lint/a11y/useSemanticElements: a fieldset cannot be the flex row of the thumbs */}
      <div
        role="group"
        aria-label={copy.group}
        className={cn(
          'flex items-center gap-0.5 transition-opacity',
          pinned
            ? 'opacity-100'
            : 'opacity-0 group-focus-within/answer:opacity-100 group-hover/answer:opacity-100 [@media(hover:none)]:opacity-100',
        )}
      >
        {/* the question is the group's name; only «sin conexión» is worth the room in a narrow panel */}
        {online ? (
          <span className="sr-only">{copy.question}</span>
        ) : (
          <span className="text-fg-muted mr-1 whitespace-nowrap text-[0.6875rem]">
            {copy.offline}
          </span>
        )}
        {thumbs.map(({ score, label, Icon }) => {
          const on = marked === score;
          return (
            <button
              key={score}
              type="button"
              aria-pressed={on}
              aria-label={label}
              title={on ? `${label}. ${copy.clearHint}` : label}
              disabled={!online || busy}
              onClick={() => void rating.press(score)}
              className={cn(THUMB, on && MARKED)}
            >
              <Icon aria-hidden="true" className="size-3.5" />
              {on ? <span>{label}</span> : null}
            </button>
          );
        })}
        <span role="status" className="text-fg-muted ml-1 whitespace-nowrap text-[0.6875rem]">
          {state.kind === 'saving' ? copy.saving : state.kind === 'thanks' ? copy.thanks : ''}
        </span>
      </div>
    </>
  );
}

/** What goes under the toolbar, at the full width of the message: the failure, the note box and
 * the comment that was given. */
export function RatingNotes({ rating, copy }: { rating: Rating; copy: Copy }) {
  const noteId = useId();
  const { state, feedback, showNote, note } = rating;
  const busy = state.kind === 'saving';
  return (
    <>
      {state.kind === 'error' ? (
        <p role="alert" className="text-destructive m-0 flex flex-wrap items-center gap-2 text-xs">
          {copy.error}
          <button
            type="button"
            onClick={rating.retry}
            className="text-fg hover:bg-surface-2 focus-visible:ring-accent border-control-border rounded-sm border px-2 py-0.5 text-[0.6875rem] focus-visible:ring-2 focus-visible:outline-none"
          >
            {copy.retry}
          </button>
        </p>
      ) : null}
      {showNote ? (
        <form
          className="border-border space-y-2 rounded-md border p-2"
          onSubmit={(event) => {
            event.preventDefault();
            void rating.sendNote();
          }}
        >
          <div className="flex items-baseline gap-2">
            <label htmlFor={noteId} className="text-xs font-medium">
              {copy.note.title}
            </label>
            <span className="text-fg-muted text-[0.6875rem]">{copy.note.optional}</span>
          </div>
          <textarea
            id={noteId}
            value={note}
            maxLength={FEEDBACK_NOTE_MAX}
            onChange={(event) => rating.setNote(event.target.value)}
            placeholder={copy.note.placeholder}
            aria-label={copy.note.label}
            rows={2}
            className="border-control-border placeholder:text-fg-muted focus-visible:ring-accent w-full resize-y rounded-sm border bg-transparent p-2 text-sm focus-visible:ring-2 focus-visible:outline-none"
          />
          <div className="flex items-center gap-2">
            <span className="data-mono text-fg-muted mr-auto text-[0.625rem]">
              {fmt(copy.note.counter, { n: note.length, max: FEEDBACK_NOTE_MAX })}
            </span>
            <Button type="button" variant="ghost" size="sm" onClick={rating.closeNote}>
              {copy.note.later}
            </Button>
            <Button type="submit" variant="outline" size="sm" disabled={busy || note.trim() === ''}>
              {copy.note.send}
            </Button>
          </div>
        </form>
      ) : null}
      {feedback?.score === 0 && feedback.comment && !showNote ? (
        <p className="text-fg-muted m-0 text-xs [overflow-wrap:anywhere]">
          {fmt(copy.note.yours, { note: feedback.comment })}
        </p>
      ) : null}
    </>
  );
}
