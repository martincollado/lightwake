// SPDX-License-Identifier: AGPL-3.0-or-later
// E90h · Sun bands: the four limits (degrees over the horizon) with a strip that names the five
// bands they cut, and the rule in words. Only the owner edits.
import { Check } from 'lucide-react';
import { useState } from 'react';
import {
  parseNumber,
  SUN_DEFAULTS,
  SUN_ORDER,
  type SunLimits,
  sunProblem,
} from '../../lib/settings.ts';
import { Button } from '../ui/button.tsx';
import { Label } from '../ui/input.tsx';
import { Panel } from './Panel.tsx';
import { FormFooter, type SettingsCopy, UnitInput, useSave } from './shared.tsx';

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
  const show = (limits: SunLimits) =>
    Object.fromEntries(
      SUN_ORDER.map((key) => [key, String(limits[key]).replace('.', ',')]),
    ) as Record<keyof SunLimits, string>;
  const [saved, setSaved] = useState(initial);
  const [values, setValues] = useState(show(initial));
  const { busy, message, setMessage, save } = useSave(copy);

  const parsed = Object.fromEntries(
    SUN_ORDER.map((key) => [key, parseNumber(values[key])]),
  ) as Record<keyof SunLimits, number | null>;
  const problem = sunProblem(parsed);
  const changed = SUN_ORDER.some((key) => parsed[key] !== saved[key]);

  return (
    <form
      className="flex flex-col gap-5"
      onSubmit={async (event) => {
        event.preventDefault();
        if (problem !== null) return;
        if (await save('sun', parsed)) setSaved(parsed as SunLimits);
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
                onChange={(event) => {
                  setValues({ ...values, [key]: event.target.value });
                  setMessage(null);
                }}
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
      <FormFooter canEdit={canEdit} message={message} ownerOnly={copy.settings.ownerOnly}>
        <Button
          type="button"
          variant="ghost"
          className="mr-auto"
          onClick={() => {
            setValues(show(SUN_DEFAULTS));
            setMessage(null);
          }}
        >
          {t.defaults}
        </Button>
        <Button
          type="button"
          variant="ghost"
          disabled={!changed}
          onClick={() => {
            setValues(show(saved));
            setMessage(null);
          }}
        >
          {copy.common.discardChanges}
        </Button>
        <Button type="submit" disabled={busy || problem !== null || !changed}>
          <Check aria-hidden="true" />
          {busy ? copy.common.saving : t.save}
        </Button>
      </FormFooter>
    </form>
  );
}
