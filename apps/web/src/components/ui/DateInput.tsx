// SPDX-License-Identifier: AGPL-3.0-or-later
// A date field for forms that save themselves. A half-typed date reads as empty in the DOM, so it
// is never passed on: only a full date, or a field really cleared. Uncontrolled, because writing
// the old value back would undo the typing.
import { type ComponentProps, useEffect, useRef } from 'react';
import { Input } from './input.tsx';

export default function DateInput({
  value,
  onValue,
  ...props
}: Omit<ComponentProps<typeof Input>, 'value' | 'onChange' | 'type' | 'ref'> & {
  value: string;
  onValue: (value: string) => void;
}) {
  const ref = useRef<HTMLInputElement>(null);
  useEffect(() => {
    const input = ref.current;
    if (input && input !== document.activeElement && input.value !== value) input.value = value;
  }, [value]);
  return (
    <Input
      {...props}
      ref={ref}
      type="date"
      defaultValue={value}
      onChange={(event) => {
        if (!event.target.validity.badInput) onValue(event.target.value);
      }}
    />
  );
}
