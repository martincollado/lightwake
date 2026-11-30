// SPDX-License-Identifier: AGPL-3.0-or-later
// The platform dropdown: shadcn Select over radix-ui, behind the same API as a native
// <select> (`<option>`/`<optgroup>` children, `value`/`defaultValue`, `onChange` with an
// event-like object, `name`/`required` for forms). The OS popup never shows.
import { Check, ChevronDown } from 'lucide-react';
import { Select as SelectPrimitive } from 'radix-ui';
import * as React from 'react';
import { cn } from '../../lib/utils.ts';

/** Radix forbids an item with value "", but a native option "" (e.g. "All") is common. */
const EMPTY = '__empty__';
const toInner = (value: string) => (value === '' ? EMPTY : value);
const fromInner = (value: string) => (value === EMPTY ? '' : value);

interface Choice {
  value: string;
  label: React.ReactNode;
  text: string;
  disabled: boolean;
}
interface Group {
  label: string | null;
  choices: Choice[];
}

function textOf(node: React.ReactNode): string {
  if (node == null || typeof node === 'boolean') return '';
  if (typeof node === 'string' || typeof node === 'number') return String(node);
  if (Array.isArray(node)) return node.map(textOf).join('');
  if (React.isValidElement<{ children?: React.ReactNode }>(node)) {
    return textOf(node.props.children);
  }
  return '';
}

/** Reads <option>/<optgroup> (also through fragments and arrays) into groups. */
function readGroups(children: React.ReactNode): Group[] {
  const groups: Group[] = [];
  let loose: Group | null = null;
  const addChoice = (el: React.ReactElement<React.ComponentProps<'option'>>, into: Group) => {
    const label = el.props.label ?? el.props.children;
    const text = textOf(label);
    into.choices.push({
      value: el.props.value == null ? text : String(el.props.value),
      label,
      text,
      disabled: Boolean(el.props.disabled),
    });
  };
  const walk = (nodes: React.ReactNode) => {
    for (const node of React.Children.toArray(nodes)) {
      if (!React.isValidElement(node)) continue;
      if (node.type === React.Fragment) {
        walk((node.props as { children?: React.ReactNode }).children);
      } else if (node.type === 'optgroup') {
        const props = node.props as React.ComponentProps<'optgroup'>;
        const group: Group = { label: props.label ?? '', choices: [] };
        for (const child of React.Children.toArray(props.children)) {
          if (React.isValidElement(child) && child.type === 'option') {
            addChoice(child as React.ReactElement<React.ComponentProps<'option'>>, group);
          }
        }
        groups.push(group);
        loose = null;
      } else if (node.type === 'option') {
        if (!loose) {
          loose = { label: null, choices: [] };
          groups.push(loose);
        }
        addChoice(node as React.ReactElement<React.ComponentProps<'option'>>, loose);
      }
    }
  };
  walk(children);
  return groups;
}

const trigger =
  'flex h-10 w-full items-center justify-between gap-2 rounded-md border border-control-border bg-transparent px-3 text-left text-sm text-fg outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:cursor-not-allowed disabled:opacity-50 data-[placeholder]:text-fg-muted aria-[invalid=true]:border-destructive';

type NativeProps = Omit<
  React.ComponentProps<'select'>,
  'value' | 'defaultValue' | 'multiple' | 'size' | 'ref'
> & {
  value?: string | number | readonly string[];
  defaultValue?: string | number | readonly string[];
};

export function Select({
  className,
  children,
  value,
  defaultValue,
  onChange,
  onBlur,
  onFocus,
  name,
  required,
  disabled,
  id,
  title,
  form,
  autoFocus,
  ...rest
}: NativeProps) {
  const groups = React.useMemo(() => readGroups(children), [children]);
  const choices = groups.flatMap((g) => g.choices);
  const controlled = value !== undefined;
  const [inner, setInner] = React.useState(() => String(defaultValue ?? choices[0]?.value ?? ''));
  const current = controlled ? String(value) : inner;
  const selected = choices.find((c) => c.value === current);
  // Same as a native select: with an unknown value nothing is shown
  const shown = selected?.label;

  const commit = (next: string) => {
    const raw = fromInner(next);
    if (!controlled) setInner(raw);
    if (!onChange) return;
    const target = { value: raw, name: name ?? '', id: id ?? '' };
    onChange({
      type: 'change',
      target,
      currentTarget: target,
      preventDefault() {},
      stopPropagation() {},
    } as unknown as React.ChangeEvent<HTMLSelectElement>);
  };

  const aria = rest as Record<string, unknown>;
  return (
    <>
      <SelectPrimitive.Root value={toInner(current)} onValueChange={commit} disabled={disabled}>
        <SelectPrimitive.Trigger
          id={id}
          title={title}
          autoFocus={autoFocus}
          onBlur={onBlur as unknown as React.FocusEventHandler<HTMLButtonElement>}
          onFocus={onFocus as unknown as React.FocusEventHandler<HTMLButtonElement>}
          className={cn(trigger, className)}
          aria-label={aria['aria-label'] as string | undefined}
          aria-labelledby={aria['aria-labelledby'] as string | undefined}
          aria-describedby={aria['aria-describedby'] as string | undefined}
          aria-invalid={aria['aria-invalid'] as React.AriaAttributes['aria-invalid']}
          data-testid={aria['data-testid'] as string | undefined}
        >
          <span className="min-w-0 flex-1 truncate">
            <SelectPrimitive.Value>{shown}</SelectPrimitive.Value>
          </span>
          <SelectPrimitive.Icon asChild>
            <ChevronDown aria-hidden="true" className="size-4 shrink-0 text-fg-muted" />
          </SelectPrimitive.Icon>
        </SelectPrimitive.Trigger>
        <SelectPrimitive.Portal>
          <SelectPrimitive.Content
            position="popper"
            sideOffset={6}
            collisionPadding={8}
            className="z-[60] max-h-[min(20rem,var(--radix-select-content-available-height))] min-w-[var(--radix-select-trigger-width)] max-w-[calc(100vw-1rem)] overflow-hidden rounded-md border border-border bg-surface text-sm text-fg shadow-[0_20px_60px_rgb(0_0_0/0.5)]"
          >
            <SelectPrimitive.Viewport className="max-h-[inherit] overflow-y-auto p-1">
              {groups.map((group) => {
                const items = group.choices.map((c) => (
                  <SelectPrimitive.Item
                    key={c.value}
                    value={toInner(c.value)}
                    disabled={c.disabled}
                    textValue={c.text}
                    className="relative flex min-h-10 cursor-pointer items-center gap-2 rounded-sm py-2 pr-8 pl-3 outline-none select-none data-[disabled]:pointer-events-none data-[disabled]:opacity-50 data-[highlighted]:bg-surface-2 data-[state=checked]:text-accent"
                  >
                    <SelectPrimitive.ItemText>{c.label}</SelectPrimitive.ItemText>
                    <SelectPrimitive.ItemIndicator className="absolute right-2 inline-flex">
                      <Check aria-hidden="true" className="size-4" />
                    </SelectPrimitive.ItemIndicator>
                  </SelectPrimitive.Item>
                ));
                if (group.label === null)
                  return <React.Fragment key={group.label ?? '__loose__'}>{items}</React.Fragment>;
                return (
                  <SelectPrimitive.Group key={group.label}>
                    <SelectPrimitive.Label className="px-3 py-2 text-xs text-fg-muted">
                      {group.label}
                    </SelectPrimitive.Label>
                    {items}
                  </SelectPrimitive.Group>
                );
              })}
            </SelectPrimitive.Viewport>
          </SelectPrimitive.Content>
        </SelectPrimitive.Portal>
      </SelectPrimitive.Root>
      {(name || required) && (
        // Native form submission and validation: a real value, not the internal sentinel.
        <input
          type="text"
          tabIndex={-1}
          aria-hidden="true"
          name={name}
          form={form}
          required={required}
          disabled={disabled}
          value={current}
          onChange={() => {}}
          className="pointer-events-none absolute size-px opacity-0"
        />
      )}
    </>
  );
}
