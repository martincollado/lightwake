// SPDX-License-Identifier: AGPL-3.0-or-later
// E90h · Sun bands: the four limits (degrees over the horizon) with a strip that names the five
// bands they cut, and the rule in words. Only the owner edits.
import { useCallback, useState } from 'react';
import { browserApi } from '../../lib/api.ts';
import { describeSave } from '../../lib/autosaveError.ts';
import { parseSun, type SunText, saveSun, sunPatch, sunText } from '../../lib/autosaveSettings.ts';
import { SUN_DEFAULTS, SUN_ORDER, type SunLimits, sunProblem } from '../../lib/settings.ts';
import { useAutosave } from '../../lib/useAutosave.ts';
import AutosaveBar from '../ui/AutosaveBar.tsx';
import { Button } from '../ui/button.tsx';
import { Label } from '../ui/input.tsx';
import UndoToast from '../ui/UndoToast.tsx';
import { Panel } from './Panel.tsx';
import { type SettingsCopy, UnitInput } from './shared.tsx';

/** The strip is a legend, not a scale: the five bands share the width like in the design. */
const BANDS = [
  { id: 'night', grow: 21, bg: 'bg-sun-night' },
  { id: 'blue', grow: 12, bg: 'bg-sun-blue' },
  { id: 'golden', grow: 32, bg: 'bg-sun-golden' },
  { id: 'raking', grow: 15, bg: 'bg-sun-raking' },
  { id: 'day', grow: 20, bg: 'bg-sun-day' },
] as const;

export default function SunForm({
  initial,
  canEdit,
  copy,
}: {
  initial: SunLimits;
  canEdit: boolean;
  copy: SettingsCopy;
}) {
  const t = copy.settings.sun;
  const auto = useAutosave<{ limits: SunText }, SunLimits, Partial<SunLimits>>({
    row: initial,
    draftOf: (row) => ({ limits: sunText(row) }),
    patchOf: (_field, draft, row) => {
      const made = sunPatch(draft.limits, row);
      return made.ok ? made : { ok: false, message: t.problem[made.problem] };
    },
    revisionOf: () => undefined,
    save: saveSun,
    reload: async () => (await browserApi().settings()).sun,
    describe: describeSave(copy.errors, copy.settings.saveFailed),
  });
  const { controller } = auto;
  const values = auto.draft.limits;
  const problem = sunProblem(parseSun(values));
  /** What «Restore defaults» overwrote, to take it back. */
  const [before, setBefore] = useState<SunText | null>(null);
  const closeUndo = useCallback(() => setBefore(null), []);
  const isDefault = SUN_ORDER.every((key) => parseSun(values)[key] === SUN_DEFAULTS[key]);

  return (
    <form
      className="flex flex-col gap-5"
      onBlur={() => void controller.flush()}
      onSubmit={(event) => {
        event.preventDefault();
        void controller.flush();
      }}
    >
      <Panel title={t.bandsTitle}>
        <ul className="flex h-11 overflow-hidden rounded-md text-center text-sm text-white">
          {BANDS.map((band) => (
            <li
              key={band.id}
              style={{ flexGrow: band.grow, flexBasis: 0 }}
              className={`${band.bg} flex min-w-0 items-center justify-center truncate px-2`}
            >
              {t.bands[band.id]}
            </li>
          ))}
        </ul>
        <div className="mt-4 grid grid-cols-1 gap-4 @md:grid-cols-2 @3xl:grid-cols-4">
          {SUN_ORDER.map((key) => (
            <div key={key}>
              <Label
                htmlFor={`sun-${key}`}
                className="normal-case tracking-normal text-[0.8125rem]"
              >
                {t[key]}
              </Label>
              <UnitInput
                id={`sun-${key}`}
                unit={t.unit}
                padClass="pr-8"
                inputMode="decimal"
                disabled={!canEdit}
                aria-invalid={problem !== null ? true : undefined}
                aria-describedby="sun-rule"
                value={values[key]}
                onChange={(event) =>
                  controller.set('limits', { ...values, [key]: event.target.value })
                }
              />
            </div>
          ))}
        </div>
        <p
          id="sun-rule"
          role={problem ? 'alert' : undefined}
          className={`mt-3 text-[0.8125rem] ${problem ? 'text-warn' : 'text-fg-muted'}`}
        >
          {problem ? t.problem[problem] : t.rule}
        </p>
      </Panel>
      {canEdit ? (
        <AutosaveBar auto={auto} copy={copy.common.autosave}>
          <Button
            type="button"
            variant="ghost"
            disabled={isDefault}
            onClick={() => {
              setBefore(values);
              controller.set('limits', sunText(SUN_DEFAULTS), true);
            }}
          >
            {t.defaults}
          </Button>
        </AutosaveBar>
      ) : (
        <p className="text-fg-muted text-sm">{copy.settings.ownerOnly}</p>
      )}
      {before ? (
        <UndoToast
          message={t.restored}
          undoLabel={copy.common.undo}
          closeLabel={copy.common.close}
          onUndo={() => {
            controller.set('limits', before, true);
            setBefore(null);
          }}
          onClose={closeUndo}
        />
      ) : null}
    </form>
  );
}
