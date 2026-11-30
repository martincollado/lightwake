// SPDX-License-Identifier: AGPL-3.0-or-later
// The editors of the eleven blocks. Each one keeps its own draft and hands the page a PATCH with
// only what the block owns; the page does the saving.
import { Plus, Trash2 } from 'lucide-react';
import { useId, useRef, useState } from 'react';
import {
  type Block,
  type Brief,
  type BriefDeliverable,
  type BriefPatch,
  fromLines,
  type Orientation,
  toLines,
} from '../../lib/brief.ts';
import type { LibraryReference } from '../../lib/references.ts';
import { Button } from '../ui/button.tsx';
import { Input, Label, Select, Textarea } from '../ui/input.tsx';
import type { BriefCopy } from './BlockView.tsx';

const CURRENCIES = ['EUR', 'USD', 'GBP'];
const ORIENTATIONS: Orientation[] = ['landscape', 'portrait', 'square'];
const num = (text: string): number | null => {
  const n = Number(text.replace(',', '.'));
  return text.trim() === '' || !Number.isFinite(n) || n < 0 ? null : n;
};

interface Props {
  block: Block;
  brief: Brief;
  copy: BriefCopy;
  busy: boolean;
  library: LibraryReference[];
  onSave: (patch: BriefPatch) => void;
  onCancel: () => void;
}

export default function BlockEditor({
  block,
  brief,
  copy,
  busy,
  library,
  onSave,
  onCancel,
}: Props) {
  const t = copy.brief;
  const id = useId();
  const [text, setText] = useState(() => {
    switch (block) {
      case 'client':
        return brief.client ?? '';
      case 'product':
        return brief.product;
      case 'piece_type':
        return brief.piece_type;
      case 'objective':
        return brief.objective;
      case 'audience':
        return brief.audience;
      case 'tone':
        return brief.tone;
      case 'key_points':
        return fromLines(brief.key_points);
      default:
        return '';
    }
  });
  const [dueDate, setDueDate] = useState(brief.due_date ?? '');
  const [launchDate, setLaunchDate] = useState(brief.launch_date ?? '');
  const [amount, setAmount] = useState(brief.budget_amount?.toString() ?? '');
  const [currency, setCurrency] = useState(brief.budget_currency ?? 'EUR');
  const [maxDuration, setMaxDuration] = useState(
    brief.constraints.max_duration_s?.toString() ?? '',
  );
  const [formats, setFormats] = useState(brief.constraints.formats.join(', '));
  const [mandatory, setMandatory] = useState(fromLines(brief.constraints.mandatory));
  const [refs, setRefs] = useState<string[]>(brief.reference_ids);
  const nextKey = useRef(0);
  const [rows, setRows] = useState<(BriefDeliverable & { key: number })[]>(() =>
    brief.deliverables.map((d) => ({ ...d, key: nextKey.current++ })),
  );

  function save() {
    switch (block) {
      case 'client':
        onSave({ client: text.trim() || null, self_initiated: false });
        return;
      case 'product':
        onSave({ product: text });
        return;
      case 'piece_type':
        onSave({ piece_type: text });
        return;
      case 'objective':
        onSave({ objective: text });
        return;
      case 'audience':
        onSave({ audience: text });
        return;
      case 'tone':
        onSave({ tone: text, reference_ids: refs });
        return;
      case 'key_points':
        onSave({ key_points: toLines(text) });
        return;
      case 'due':
        onSave({ due_date: dueDate || null, launch_date: launchDate || null });
        return;
      case 'budget': {
        const value = num(amount);
        onSave(
          value === null
            ? { budget_amount: null, budget_currency: null }
            : { budget_amount: value, budget_currency: currency },
        );
        return;
      }
      case 'constraints':
        onSave({
          constraints: {
            max_duration_s: num(maxDuration),
            formats: formats
              .split(',')
              .map((f) => f.trim())
              .filter(Boolean),
            mandatory: toLines(mandatory),
          },
        });
        return;
      case 'deliverables':
        onSave({
          deliverables: rows
            .filter((r) => r.name || r.format || r.duration_s)
            .map(({ key: _key, ...d }) => d),
        });
        return;
    }
  }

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
        onChange={(e) => setText(e.target.value)}
      />
      {hint ? (
        <p id={`${id}-h`} className="text-fg-muted mt-1 text-xs">
          {hint}
        </p>
      ) : null}
    </div>
  );

  return (
    <form
      className="flex flex-col gap-3"
      onSubmit={(e) => {
        e.preventDefault();
        save();
      }}
    >
      {block === 'client' ? (
        <div>
          <Label htmlFor={`${id}-t`}>{t.labels.client}</Label>
          <Input
            id={`${id}-t`}
            value={text}
            placeholder={t.hints.clientName}
            onChange={(e) => setText(e.target.value)}
          />
        </div>
      ) : null}
      {block === 'product' || block === 'piece_type' ? (
        <div>
          <Label htmlFor={`${id}-t`} className="sr-only">
            {t.fields[block]}
          </Label>
          <Input id={`${id}-t`} value={text} onChange={(e) => setText(e.target.value)} />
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
                          setRefs(
                            e.target.checked ? [...refs, r.id] : refs.filter((x) => x !== r.id),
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
            <Input
              id={`${id}-d`}
              type="date"
              value={dueDate}
              onChange={(e) => setDueDate(e.target.value)}
            />
          </div>
          <div>
            <Label htmlFor={`${id}-l`}>{t.labels.launchDate}</Label>
            <Input
              id={`${id}-l`}
              type="date"
              value={launchDate}
              onChange={(e) => setLaunchDate(e.target.value)}
            />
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
              onChange={(e) => setAmount(e.target.value)}
            />
          </div>
          <div>
            <Label htmlFor={`${id}-c`}>{t.labels.currency}</Label>
            <Select id={`${id}-c`} value={currency} onChange={(e) => setCurrency(e.target.value)}>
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
                onChange={(e) => setMaxDuration(e.target.value)}
              />
            </div>
            <div>
              <Label htmlFor={`${id}-f`}>{t.labels.formats}</Label>
              <Input
                id={`${id}-f`}
                value={formats}
                aria-describedby={`${id}-fh`}
                onChange={(e) => setFormats(e.target.value)}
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
              onChange={(e) => setMandatory(e.target.value)}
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
                  value={row.duration_s?.toString() ?? ''}
                  onChange={(e) =>
                    setRows(
                      rows.map((r, j) => (j === i ? { ...r, duration_s: num(e.target.value) } : r)),
                    )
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
                  onClick={() => setRows(rows.filter((_, j) => j !== i))}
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
                    key: nextKey.current++,
                    name: '',
                    format: '',
                    duration_s: null,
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
      <div className="flex justify-end gap-2">
        <Button type="button" variant="ghost" size="sm" onClick={onCancel} disabled={busy}>
          {copy.common.cancel}
        </Button>
        <Button type="submit" size="sm" disabled={busy}>
          {busy ? copy.common.saving : copy.common.save}
        </Button>
      </div>
    </form>
  );
}
