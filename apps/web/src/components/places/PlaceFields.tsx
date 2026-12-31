// SPDX-License-Identifier: AGPL-3.0-or-later
// The fields of a place of «My sites»: name and indoors or outdoors, the rest behind «More
// details». The same ones add a place and edit it.
import { useId } from 'react';
import type { Messages } from '../../lib/i18n/index.ts';
import type { PlaceDraft } from '../../lib/places.ts';
import { Input, Label, Textarea } from '../ui/input.tsx';
import { SettingToggle } from './SettingToggle.tsx';

export default function PlaceFields({
  draft,
  onChange,
  copy,
}: {
  draft: PlaceDraft;
  onChange: <K extends keyof PlaceDraft>(key: K, value: PlaceDraft[K]) => void;
  copy: Pick<Messages, 'places' | 'sitesEdit'>;
}) {
  const t = copy.places.form;
  const id = useId();
  const hasDetails = Boolean(draft.mapQuery || draft.place || draft.access || draft.notes);
  const lines = [
    ['mapQuery', t.address],
    ['place', t.place],
    ['timezone', t.timezone],
  ] as const;
  const texts = [
    ['access', t.access],
    ['notes', t.notes],
  ] as const;
  return (
    <>
      <div>
        <Label htmlFor={`${id}-name`}>{t.name}</Label>
        <Input
          id={`${id}-name`}
          className="text-base md:text-sm"
          autoComplete="off"
          maxLength={300}
          value={draft.name}
          onChange={(event) => onChange('name', event.target.value)}
        />
      </div>
      <SettingToggle
        value={draft.setting}
        onChange={(setting) => onChange('setting', setting)}
        copy={copy.sitesEdit.fields}
      />
      {/* Open when there is something in it; React only touches it when that changes. */}
      <details open={hasDetails || undefined}>
        <summary className="min-h-11 cursor-pointer content-center rounded-sm text-sm outline-none focus-visible:ring-2 focus-visible:ring-accent">
          {t.more}
        </summary>
        <div className="space-y-4 pt-2">
          {lines.map(([key, label]) => (
            <div key={key}>
              <Label htmlFor={`${id}-${key}`}>{label}</Label>
              <Input
                id={`${id}-${key}`}
                className="text-base md:text-sm"
                autoComplete="off"
                spellCheck={false}
                value={draft[key]}
                onChange={(event) => onChange(key, event.target.value)}
              />
            </div>
          ))}
          {texts.map(([key, label]) => (
            <div key={key}>
              <Label htmlFor={`${id}-${key}`}>{label}</Label>
              <Textarea
                id={`${id}-${key}`}
                className="text-base md:text-sm"
                value={draft[key]}
                onChange={(event) => onChange(key, event.target.value)}
              />
            </div>
          ))}
        </div>
      </details>
    </>
  );
}
