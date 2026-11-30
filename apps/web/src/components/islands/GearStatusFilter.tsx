// SPDX-License-Identifier: AGPL-3.0-or-later
// The status filter of the inventory GET form: the platform dropdown, submitted as `estado`.
import { Select } from '../ui/input.tsx';

interface Props {
  id: string;
  name: string;
  value: string;
  anyLabel: string;
  options: { value: string; label: string }[];
}

export default function GearStatusFilter({ id, name, value, anyLabel, options }: Props) {
  return (
    <Select id={id} name={name} defaultValue={value} className="h-9 w-auto min-w-36">
      <option value="">{anyLabel}</option>
      {options.map((o) => (
        <option key={o.value} value={o.value}>
          {o.label}
        </option>
      ))}
    </Select>
  );
}
