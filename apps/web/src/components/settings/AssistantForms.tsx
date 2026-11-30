// SPDX-License-Identifier: AGPL-3.0-or-later
// E90j · Assistant: the on/off switch (saved when you flip it), the daily uses per specialist, and
// the model price in the side column (what the backend reads to answer or refuse). Only the owner
// edits; everybody else sees the values.
import { Check } from 'lucide-react';
import { useState } from 'react';
import { ApiError, browserApi } from '../../lib/api.ts';
import { CAPS_DEFAULT_KEY, parseCap, parsePrice } from '../../lib/settings.ts';
import { Button } from '../ui/button.tsx';
import { Label } from '../ui/input.tsx';
import { Switch } from '../ui/switch.tsx';
import { Panel } from './Panel.tsx';
import {
  Feedback,
  FormFooter,
  type Message,
  type SettingsCopy,
  UnitInput,
  useSave,
} from './shared.tsx';

/** "Asistente activado": flipping it saves at once, and the card says what happened. */
export function AssistantSwitch({
  initial,
  canEdit,
  copy,
}: {
  initial: boolean;
  canEdit: boolean;
  copy: SettingsCopy;
}) {
  const t = copy.settings.assistant;
  const [enabled, setEnabled] = useState(initial);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<Message>(null);

  async function flip(next: boolean) {
    setBusy(true);
    setMessage(null);
    try {
      await browserApi().putSettings('assistant-enabled', { enabled: next });
      setEnabled(next);
      setMessage({ tone: 'ok', text: copy.common.saved });
    } catch (error) {
      const kind = error instanceof ApiError ? error.kind : 'unknown';
      setMessage({ tone: 'error', text: copy.errors[kind] ?? copy.settings.saveFailed });
    } finally {
      setBusy(false);
    }
  }

  return (
    <Panel>
      <div className="flex items-center justify-between gap-4">
        <div className="min-w-0">
          <p id="assistant-enabled-label" className="font-display text-base font-medium">
            {t.enabledTitle}
          </p>
          <p
            id="assistant-enabled-help"
            className="text-fg-muted mt-0.5 text-[0.8125rem] leading-snug"
          >
            {t.model.enabledHelp}
          </p>
        </div>
        <div className="flex shrink-0 items-center gap-2.5">
          <span className="text-sm" aria-hidden="true">
            {enabled ? copy.settings.on : copy.settings.off}
          </span>
          <Switch
            checked={enabled}
            disabled={!canEdit || busy}
            aria-labelledby="assistant-enabled-label"
            aria-describedby="assistant-enabled-help"
            onCheckedChange={(next) => void flip(next)}
          />
        </div>
      </div>
      {message ? (
        <div className="mt-3">
          <Feedback message={message} />
        </div>
      ) : null}
    </Panel>
  );
}

export function AssistantCaps({
  initial,
  specialists,
  canEdit,
  copy,
}: {
  initial: Record<string, number>;
  specialists: string[];
  canEdit: boolean;
  copy: SettingsCopy;
}) {
  const t = copy.settings.assistant;
  const keys = [CAPS_DEFAULT_KEY, ...specialists];
  const fromSaved = (saved: Record<string, number>) =>
    Object.fromEntries(
      keys.map((key) => [key, saved[key] === undefined ? '' : String(saved[key])]),
    );
  const [saved, setSaved] = useState(initial);
  const [values, setValues] = useState<Record<string, string>>(fromSaved(initial));
  const { busy, message, setMessage, save } = useSave(copy);

  const parsed = keys.map((key) => [key, parseCap(values[key] ?? '')] as const);
  const invalid = parsed.some(([, value]) => value === 'invalid');
  const changed = keys.some((key) => (values[key] ?? '') !== (fromSaved(saved)[key] ?? ''));
  const label = (key: string) =>
    key === CAPS_DEFAULT_KEY
      ? t.default
      : (t.specialists[key as keyof typeof t.specialists] ?? key);

  return (
    <form
      className="flex flex-col gap-5"
      onSubmit={async (event) => {
        event.preventDefault();
        if (invalid) return;
        const caps: Record<string, number> = {};
        for (const [key, value] of parsed) if (typeof value === 'number') caps[key] = value;
        if (await save('assistant', { caps })) setSaved(caps);
      }}
    >
      <section className="bg-surface border-border overflow-hidden rounded-[var(--radius)] border">
        <div className="px-5 pt-5 pb-3">
          <h3 className="font-display text-base font-medium">{t.capsTitle}</h3>
          <p className="text-fg-muted mt-0.5 text-[0.8125rem]">{t.body}</p>
        </div>
        <ul className="divide-border border-border divide-y border-t">
          {keys.map((key) => {
            const isDefault = key === CAPS_DEFAULT_KEY;
            return (
              <li key={key} className="flex items-center justify-between gap-4 px-5 py-2.5">
                <Label
                  htmlFor={`cap-${key}`}
                  className="m-0 p-0 text-sm normal-case tracking-normal text-fg"
                >
                  {label(key)}
                </Label>
                <div className="w-40 shrink-0">
                  <UnitInput
                    id={`cap-${key}`}
                    unit={(values[key] ?? '').trim() === '' ? '' : t.uses}
                    padClass={(values[key] ?? '').trim() === '' ? 'pr-3' : 'pr-14'}
                    inputMode="numeric"
                    disabled={!canEdit}
                    placeholder={isDefault ? '' : t.asAll}
                    aria-invalid={invalid ? true : undefined}
                    value={values[key] ?? ''}
                    onChange={(event) => {
                      setValues({ ...values, [key]: event.target.value });
                      setMessage(null);
                    }}
                  />
                </div>
              </li>
            );
          })}
        </ul>
      </section>
      {invalid ? (
        <p role="alert" className="text-warn text-sm">
          {t.invalid}
        </p>
      ) : null}
      <FormFooter canEdit={canEdit} message={message} ownerOnly={copy.settings.ownerOnly}>
        <Button
          type="button"
          variant="ghost"
          disabled={!changed}
          onClick={() => {
            setValues(fromSaved(saved));
            setMessage(null);
          }}
        >
          {copy.common.discardChanges}
        </Button>
        <Button type="submit" disabled={busy || invalid || !changed}>
          <Check aria-hidden="true" />
          {busy ? copy.common.saving : t.save}
        </Button>
      </FormFooter>
    </form>
  );
}

export function AssistantPrice({
  initial,
  canEdit,
  copy,
}: {
  initial: [number, number] | null;
  canEdit: boolean;
  copy: SettingsCopy;
}) {
  const t = copy.settings.assistant.model;
  const [priceIn, setPriceIn] = useState(initial ? String(initial[0]).replace('.', ',') : '');
  const [priceOut, setPriceOut] = useState(initial ? String(initial[1]).replace('.', ',') : '');
  const { busy, message, setMessage, save } = useSave(copy);
  const price = parsePrice(priceIn, priceOut);
  const invalid = price === 'invalid';

  return (
    <Panel title={t.priceTitle}>
      <form
        className="flex flex-col gap-3"
        onSubmit={(event) => {
          event.preventDefault();
          if (!invalid) void save('assistant-price', { price_per_mtok: price });
        }}
      >
        <p className="text-fg-muted text-[0.8125rem] leading-snug">{t.priceHelp}</p>
        {(
          [
            ['price-in', t.priceIn, priceIn, setPriceIn],
            ['price-out', t.priceOut, priceOut, setPriceOut],
          ] as const
        ).map(([id, label, value, set]) => (
          <div key={id}>
            <Label htmlFor={id} className="normal-case tracking-normal text-[0.8125rem]">
              {label}
            </Label>
            <UnitInput
              id={id}
              unit={t.priceUnit}
              padClass="pr-14"
              inputMode="decimal"
              disabled={!canEdit}
              aria-invalid={invalid ? true : undefined}
              value={value}
              onChange={(event) => {
                set(event.target.value);
                setMessage(null);
              }}
            />
          </div>
        ))}
        {invalid ? (
          <p role="alert" className="text-warn text-[0.8125rem]">
            {t.priceInvalid}
          </p>
        ) : null}
        {canEdit ? (
          <>
            <Feedback message={message} />
            <Button type="submit" variant="outline" disabled={busy || invalid}>
              <Check aria-hidden="true" />
              {busy ? copy.common.saving : t.priceSave}
            </Button>
          </>
        ) : (
          <p className="text-fg-muted text-sm">{copy.settings.ownerOnly}</p>
        )}
      </form>
    </Panel>
  );
}
