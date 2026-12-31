// SPDX-License-Identifier: AGPL-3.0-or-later
// One voice for the whole project (ADR-058), above the voice blocks: who narrates, who does not,
// and the narrator picker behind «Change». A choice applies at once, with Undo.
import { Mic, Sparkles } from 'lucide-react';
import { useCallback, useState } from 'react';
import { ApiError, browserApi } from '../../lib/api.ts';
import type { AudioVoice, NarratorBrief } from '../../lib/audio.ts';
import { fmt, type Locale, type Messages, plural } from '../../lib/i18n/index.ts';
import {
  otherVoices,
  type ProjectNarratorResult,
  saveProjectNarrator,
} from '../../lib/narratorVoice.ts';
import UndoToast from '../ui/UndoToast.tsx';
import NarratorPicker from './NarratorPicker.tsx';

export type ProjectNarratorCopy = Pick<Messages, 'narrator' | 'common' | 'errors'>;

export default function ProjectNarratorRow({
  slug,
  locale,
  narrator,
  updatedAt,
  options,
  voice,
  canEdit,
  onSaved,
  onReload,
  copy,
}: {
  slug: string;
  locale: Locale;
  narrator: NarratorBrief | null;
  /** The project's revision, as read with `narrator`. */
  updatedAt: string | undefined;
  /** The live narrators to pick from; empty for whoever cannot pick. */
  options: NarratorBrief[] | undefined;
  voice: readonly AudioVoice[];
  canEdit: boolean;
  onSaved: (result: ProjectNarratorResult) => void;
  /** Reads the voice again: after losing a race or a failed write. */
  onReload: () => Promise<void>;
  copy: ProjectNarratorCopy;
}) {
  const t = copy.narrator;
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ tone: 'ok' | 'error' | 'warn'; text: string } | null>(
    null,
  );
  const [undo, setUndo] = useState<{
    previous: string | null;
    current: string | null;
    updatedAt: string;
    text: string;
  } | null>(null);
  const dismiss = useCallback(() => setUndo(null), []);

  async function write(
    narratorId: string | null,
    seen: { narratorId: string | null; updatedAt: string | undefined },
  ) {
    if (busy) return null;
    setBusy(true);
    setMessage(null);
    setUndo(null);
    let failed: string;
    try {
      const out = await saveProjectNarrator(
        (body) => browserApi().setProjectNarrator(slug, body),
        narratorId,
        seen,
      );
      if (out.kind === 'saved') {
        onSaved(out.result);
        setBusy(false);
        return out.result;
      }
      failed = t.conflict;
    } catch (error) {
      failed = copy.errors[error instanceof ApiError ? error.kind : 'unknown'];
    }
    // What shows is what the server has, as far as it can be read.
    await onReload().catch(() => {});
    setMessage({ tone: 'error', text: failed });
    setBusy(false);
    return null;
  }

  async function pick(id: string | null) {
    const previous = narrator;
    const result = await write(id, { narratorId: previous?.id ?? null, updatedAt });
    if (!result) return;
    const name = result.default_narrator?.name;
    const text = name ? fmt(t.projectSet, { name }) : t.projectCleared;
    // An archived narrator cannot be picked again, so there is no way back to offer.
    if (previous?.archived) {
      setMessage({ tone: 'warn', text: `${text} ${fmt(t.archivedGone, { name: previous.name })}` });
      return;
    }
    setUndo({
      previous: previous?.id ?? null,
      current: result.default_narrator?.id ?? null,
      updatedAt: result.updated_at,
      text,
    });
  }

  async function revert() {
    if (!undo) return;
    const result = await write(undo.previous, {
      narratorId: undo.current,
      updatedAt: undo.updatedAt,
    });
    if (result) setMessage({ tone: 'ok', text: t.undone });
  }

  const others = otherVoices(voice, narrator?.id);
  const codes = new Intl.ListFormat(locale).format(others);
  const summary = !narrator
    ? others.length > 0
      ? `${t.projectNoneLine}. ${fmt(t.projectNoneOwn, { codes })}`
      : t.projectNoneLine
    : voice.length === 0
      ? t.projectEmpty
      : others.length > 0
        ? plural(locale, t.projectBut, voice.length, { codes })
        : plural(locale, t.projectAll, voice.length);
  const editable = canEdit && options !== undefined;
  const Icon = narrator?.kind === 'ai' ? Sparkles : Mic;

  const body = (
    <>
      <span className="bg-surface-2 flex size-10 shrink-0 items-center justify-center rounded-full">
        <Icon className="size-4" aria-hidden="true" />
      </span>
      <span className="min-w-0 flex-1">
        <span className="block text-sm font-semibold break-words">
          {narrator ? fmt(t.projectTitle, { name: narrator.name }) : t.projectNone}
          {narrator?.archived ? (
            <span className="text-warn font-normal"> · {t.archived}</span>
          ) : null}
        </span>
        <span className="text-fg-muted block text-xs break-words">{summary}</span>
      </span>
    </>
  );

  return (
    <div className="grid min-w-0 gap-2">
      {editable ? (
        <NarratorPicker
          current={narrator}
          options={options}
          onPick={pick}
          copy={t}
          label={t.projectLabel}
          noneLabel={t.projectClear}
          note={narrator?.archived ? t.archivedKeeps : undefined}
          triggerClassName="bg-surface border-border gap-3 rounded-lg p-4"
          trigger={
            <>
              {body}
              <span className="bg-surface-2 shrink-0 rounded-md px-3 py-2 text-sm font-medium">
                {narrator ? t.change : t.choose}
              </span>
            </>
          }
        />
      ) : (
        <div className="border-border bg-surface flex items-center gap-3 rounded-lg border p-4">
          {body}
        </div>
      )}
      <p
        role="status"
        className={
          message
            ? `text-xs ${message.tone === 'error' ? 'text-destructive' : message.tone === 'warn' ? 'text-warn' : 'text-fg-muted'}`
            : 'sr-only'
        }
      >
        {message?.text ?? ''}
      </p>
      {undo ? (
        <UndoToast
          message={undo.text}
          undoLabel={t.undo}
          closeLabel={copy.common.close}
          busy={busy}
          onUndo={() => void revert()}
          onClose={dismiss}
        />
      ) : null}
    </div>
  );
}
