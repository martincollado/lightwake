// SPDX-License-Identifier: AGPL-3.0-or-later
// The editors of the eleven blocks. Each one saves what it owns as it is written; «Done» closes it.
import { Plus, Trash2 } from 'lucide-react';
import { useCallback, useEffect, useId, useRef, useState } from 'react';
import { type BriefDraft, briefDraft, briefFieldPatch } from '../../lib/autosaveBrief.ts';
import { describeSave } from '../../lib/autosaveError.ts';
import type { Block, Brief, BriefPatch, Orientation } from '../../lib/brief.ts';
import { type LeaveRef, useLeaveGuard } from '../../lib/leaveGuard.ts';
import type { LibraryReference } from '../../lib/references.ts';
import { useAutosave } from '../../lib/useAutosave.ts';
import AutosaveBar, { FieldError } from '../ui/AutosaveBar.tsx';
import { Button } from '../ui/button.tsx';
import DateInput from '../ui/DateInput.tsx';
import { Input, Label, Select, Textarea } from '../ui/input.tsx';
import UndoToast from '../ui/UndoToast.tsx';
import type { BriefCopy } from './BlockView.tsx';

const CURRENCIES = ['EUR', 'USD', 'GBP'];
const ORIENTATIONS: Orientation[] = ['landscape', 'portrait', 'square'];

interface Props {
  block: Block;
  brief: Brief;
  copy: BriefCopy;
  library: LibraryReference[];
  leaving: LeaveRef;
  onSave: (patch: BriefPatch & { expected_updated_at?: string }) => Promise<Brief>;
  reload: () => Promise<Brief>;
  onDone: () => void;
}

export default function BlockEditor({
  block,
  brief,
  copy,
  library,
  leaving,
  onSave,
  reload,
  onDone,
}: Props) {
  const t = copy.brief;
  const id = useId();
  const auto = useAutosave<BriefDraft, Brief, BriefPatch>({
    row: brief,
    draftOf: (row) => briefDraft(block, row),
    patchOf: (field, draft, row) => {
      const made = briefFieldPatch(block, field, draft, row);
      return made.ok ? made : { ok: false, message: t.invalidNumber };
    },
    revisionOf: (row) => row.updated_at ?? undefined,
    save: onSave,
    reload,
    describe: describeSave(copy.errors, copy.brief.errors.saveFailed),
  });
  const { controller, draft } = auto;
  const guard = useLeaveGuard(controller, leaving);
  useEffect(() => controller.adopt(brief), [controller, brief]);
  const set = <K extends keyof BriefDraft>(field: K, value: BriefDraft[K], now = false) =>
    controller.set(field, value, now);
  const blur = () => void controller.flush();
  const { text, dueDate, launchDate, amount, currency, maxDuration, formats, mandatory, refs } =
    draft;
  const rows = draft.rows;
  const [removed, setRemoved] = useState<{ row: BriefDraft['rows'][number]; at: number } | null>(
    null,
  );
  const closeToast = useCallback(() => setRemoved(null), []);
  const done = async () => {
    if (await guard.leave()) onDone();
  };
  const setRows = (next: BriefDraft['rows'], now = false) => set('rows', next, now);

  const area = (label: string, hint?: string, rowsN = 3) => (
    <div>
      <Label htmlFor={`${id}-t`} className="sr-only">
        {label}
      </Label>
      <Textarea
        id={`${id}-t`}
        rows={rowsN}
        value={text}
        aria-describedby={hint ? `${id}-h` : undefined}
        onChange={(e) => set('text', e.target.value)}
        onBlur={blur}
      />
      {hint ? (
        <p id={`${id}-h`} className="text-fg-muted mt-1 text-xs">
          {hint}
        </p>
      ) : null}
    </div>
  );

  // Opening the block means writing in it: the cursor goes in, after what is already there.
  const form = useRef<HTMLFormElement>(null);
  useEffect(() => {
    const first = form.current?.querySelector<HTMLElement>('input, textarea, select');
    first?.focus();
    if (first instanceof HTMLTextAreaElement || (first as HTMLInputElement)?.type === 'text')
      (first as HTMLInputElement).setSelectionRange(1e6, 1e6);
  }, []);

  return (
    <form
      ref={form}
      className="flex flex-col gap-3"
      onSubmit={(e) => {
        e.preventDefault();
        void done();
      }}
    >
      {block === 'client' ? (
        <div>
          <Label htmlFor={`${id}-t`}>{t.labels.client}</Label>
          <Input
            id={`${id}-t`}
            value={text}
            placeholder={t.hints.clientName}
            onChange={(e) => set('text', e.target.value)}
            onBlur={blur}
          />
        </div>
      ) : null}
      {block === 'product' || block === 'piece_type' ? (
        <div>
          <Label htmlFor={`${id}-t`} className="sr-only">
            {t.fields[block]}
          </Label>
          <Input
            id={`${id}-t`}
            value={text}
            onChange={(e) => set('text', e.target.value)}
            onBlur={blur}
          />
        </div>
      ) : null}
      {block === 'objective' ? area(t.fields.objective) : null}
      {block === 'audience' ? area(t.fields.audience, t.hints.audience, 2) : null}
      {block === 'key_points' ? area(t.fields.key_points, t.hints.keyPointsHelp, 4) : null}
      {block === 'tone' ? (
        <>
          {area(t.fields.tone, undefined, 2)}
          <fieldset className="m-0 border-0 p-0">
            <legend className="label-mono pb-1.5">{t.references.pick}</legend>
            {library.length === 0 ? (
              <p className="text-fg-muted text-sm">{t.references.none}</p>
            ) : (
              <ul className="flex flex-wrap gap-2">
                {library.map((r) => (
                  <li key={r.id}>
                    <label className="border-control-border has-[:checked]:border-fg flex min-h-9 cursor-pointer items-center gap-2 rounded-md border px-2.5 text-sm">
                      <input
                        type="checkbox"
                        checked={refs.includes(r.id)}
                        onChange={(e) =>
                          set(
                            'refs',
                            e.target.checked ? [...refs, r.id] : refs.filter((x) => x !== r.id),
                            true,
                          )
                        }
                      />
                      {r.title || t.references.untitled}
                    </label>
                  </li>
                ))}
              </ul>
            )}
          </fieldset>
        </>
      ) : null}
      {block === 'due' ? (
        <div className="grid gap-3 sm:grid-cols-2">
          <div>
            <Label htmlFor={`${id}-d`}>{t.labels.dueDate}</Label>
            <DateInput id={`${id}-d`} value={dueDate} onValue={(v) => set('dueDate', v)} />
          </div>
          <div>
            <Label htmlFor={`${id}-l`}>{t.labels.launchDate}</Label>
            <DateInput id={`${id}-l`} value={launchDate} onValue={(v) => set('launchDate', v)} />
          </div>
        </div>
      ) : null}
      {block === 'budget' ? (
        <div className="grid gap-3 sm:grid-cols-[1fr_8rem]">
          <div>
            <Label htmlFor={`${id}-a`}>{t.labels.amount}</Label>
            <Input
              id={`${id}-a`}
              inputMode="decimal"
              value={amount}
              aria-invalid={auto.invalid.amount ? true : undefined}
              onChange={(e) => set('amount', e.target.value)}
              onBlur={blur}
            />
            <FieldError message={auto.invalid.amount} />
          </div>
          <div>
            <Label htmlFor={`${id}-c`}>{t.labels.currency}</Label>
            <Select
              id={`${id}-c`}
              value={currency}
              onChange={(e) => set('currency', e.target.value, true)}
            >
              {[...new Set([...CURRENCIES, currency])].map((c) => (
                <option key={c} value={c}>
                  {c}
                </option>
              ))}
            </Select>
          </div>
        </div>
      ) : null}
      {block === 'constraints' ? (
        <div className="grid gap-3">
          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <Label htmlFor={`${id}-m`}>{t.labels.maxDuration}</Label>
              <Input
                id={`${id}-m`}
                inputMode="decimal"
                value={maxDuration}
                aria-invalid={auto.invalid.maxDuration ? true : undefined}
                onChange={(e) => set('maxDuration', e.target.value)}
                onBlur={blur}
              />
              <FieldError message={auto.invalid.maxDuration} />
            </div>
            <div>
              <Label htmlFor={`${id}-f`}>{t.labels.formats}</Label>
              <Input
                id={`${id}-f`}
                value={formats}
                aria-describedby={`${id}-fh`}
                onChange={(e) => set('formats', e.target.value)}
                onBlur={blur}
              />
              <p id={`${id}-fh`} className="text-fg-muted mt-1 text-xs">
                {t.hints.formatsHelp}
              </p>
            </div>
          </div>
          <div>
            <Label htmlFor={`${id}-o`}>{t.labels.mandatory}</Label>
            <Textarea
              id={`${id}-o`}
              rows={2}
              value={mandatory}
              aria-describedby={`${id}-oh`}
              onChange={(e) => set('mandatory', e.target.value)}
              onBlur={blur}
            />
            <p id={`${id}-oh`} className="text-fg-muted mt-1 text-xs">
              {t.hints.mandatoryHelp}
            </p>
          </div>
        </div>
      ) : null}
      {block === 'deliverables' ? (
        <div className="flex flex-col gap-3">
          {rows.map((row, i) => (
            <div
              key={row.key}
              className="border-border grid gap-2 rounded-md border p-3 sm:grid-cols-[1fr_1fr_6rem_9rem_auto]"
            >
              <div>
                <Label htmlFor={`${id}-n${i}`}>{t.labels.deliverableName}</Label>
                <Input
                  id={`${id}-n${i}`}
                  value={row.name}
                  onBlur={blur}
                  onChange={(e) =>
                    setRows(rows.map((r, j) => (j === i ? { ...r, name: e.target.value } : r)))
                  }
                />
              </div>
              <div>
                <Label htmlFor={`${id}-f${i}`}>{t.labels.deliverableFormat}</Label>
                <Input
                  id={`${id}-f${i}`}
                  value={row.format}
                  onBlur={blur}
                  onChange={(e) =>
                    setRows(rows.map((r, j) => (j === i ? { ...r, format: e.target.value } : r)))
                  }
                />
              </div>
              <div>
                <Label htmlFor={`${id}-s${i}`}>{t.labels.deliverableDuration}</Label>
                <Input
                  id={`${id}-s${i}`}
                  inputMode="decimal"
                  value={row.duration}
                  onBlur={blur}
                  onChange={(e) =>
                    setRows(rows.map((r, j) => (j === i ? { ...r, duration: e.target.value } : r)))
                  }
                />
              </div>
              <div>
                <Label htmlFor={`${id}-o${i}`}>{t.labels.deliverableOrientation}</Label>
                <Select
                  id={`${id}-o${i}`}
                  value={row.orientation ?? ''}
                  onChange={(e) =>
                    setRows(
                      rows.map((r, j) =>
                        j === i
                          ? { ...r, orientation: (e.target.value || null) as Orientation | null }
                          : r,
                      ),
                      true,
                    )
                  }
                >
                  <option value="">{t.deliverables.unset}</option>
                  {ORIENTATIONS.map((o) => (
                    <option key={o} value={o}>
                      {copy.enums.orientation[o]}
                    </option>
                  ))}
                </Select>
              </div>
              <div className="flex items-end">
                <Button
                  type="button"
                  variant="ghost"
                  size="icon"
                  aria-label={t.deliverables.remove}
                  onClick={() => {
                    setRemoved({ row, at: i });
                    setRows(
                      rows.filter((_, j) => j !== i),
                      true,
                    );
                  }}
                >
                  <Trash2 aria-hidden="true" />
                </Button>
              </div>
            </div>
          ))}
          <div>
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() =>
                setRows([
                  ...rows,
                  {
                    key: Math.max(-1, ...rows.map((r) => r.key)) + 1,
                    name: '',
                    format: '',
                    duration: '',
                    orientation: null,
                  },
                ])
              }
            >
              <Plus aria-hidden="true" />
              {t.deliverables.add}
            </Button>
          </div>
        </div>
      ) : null}
      <FieldError message={auto.invalid.rows} />
      <AutosaveBar
        auto={auto}
        copy={copy.common.autosave}
        onDiscard={
          guard.unsaved
            ? () => {
                guard.discard();
                onDone();
              }
            : undefined
        }
      >
        <Button type="submit" variant="outline" size="sm">
          {copy.common.done}
        </Button>
      </AutosaveBar>
      {removed ? (
        <UndoToast
          message={t.deliverables.removed}
          undoLabel={copy.common.undo}
          closeLabel={copy.common.close}
          onClose={closeToast}
          onUndo={() => {
            const next = [...rows];
            const key = Math.max(-1, ...rows.map((r) => r.key)) + 1;
            next.splice(removed.at, 0, { ...removed.row, key });
            setRows(next, true);
            setRemoved(null);
          }}
        />
      ) : null}
    </form>
  );
}
