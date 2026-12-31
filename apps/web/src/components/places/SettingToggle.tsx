// SPDX-License-Identifier: AGPL-3.0-or-later
// Interior or exterior, as two halves of one control (native radios, so arrows and labels come
// for free), and the icon that goes with each.
import { House, MapPin, Trees } from 'lucide-react';
import { useId } from 'react';
import type { SiteSetting } from '../../lib/types.ts';
import { cn } from '../../lib/utils.ts';

export const SETTING_ICONS = { interior: House, exterior: Trees };

export function SettingIcon({
  setting,
  className,
}: {
  setting: SiteSetting | null | undefined;
  className?: string;
}) {
  const Icon = setting ? SETTING_ICONS[setting] : MapPin;
  return <Icon className={cn('size-4 shrink-0', className)} aria-hidden="true" />;
}

export function SettingToggle({
  value,
  onChange,
  copy,
  hideLegend = false,
  className,
}: {
  value: SiteSetting | null;
  onChange: (value: SiteSetting) => void;
  copy: { setting: string; interior: string; exterior: string };
  hideLegend?: boolean;
  className?: string;
}) {
  const name = useId();
  return (
    <fieldset className={cn('min-w-0 border-0 p-0', className)}>
      <legend className={hideLegend ? 'sr-only' : 'label-mono pb-1.5'}>{copy.setting}</legend>
      <div className="flex gap-1 rounded-md bg-surface-2 p-1">
        {(['interior', 'exterior'] as const).map((option) => (
          <label
            key={option}
            className={cn(
              'flex min-h-12 flex-1 cursor-pointer items-center justify-center gap-2 rounded-sm border px-3 text-sm has-focus-visible:ring-2 has-focus-visible:ring-accent @min-[360px]:min-h-9 pointer-coarse:min-h-11',
              value === option
                ? 'border-accent bg-accent-soft text-fg'
                : 'border-transparent text-fg-muted hover:text-fg',
            )}
          >
            <input
              type="radio"
              name={name}
              className="sr-only"
              checked={value === option}
              onChange={() => onChange(option)}
            />
            <SettingIcon setting={option} />
            {copy[option]}
          </label>
        ))}
      </div>
    </fieldset>
  );
}
