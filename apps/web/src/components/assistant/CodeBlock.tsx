// SPDX-License-Identifier: AGPL-3.0-or-later
// A fenced code block of a reply: the language, the code in a scrollable `<pre>` and a button that
// copies it. The code is text (React escapes it); nothing in it is ever run or linked.
import { Check, Copy as CopyIcon } from 'lucide-react';
import { type ReactNode, useEffect, useRef, useState } from 'react';
import type { Messages } from '../../lib/i18n/index.ts';

type Copy = Messages['assistant']['chat']['actions'];

/** Writes to the clipboard; false when the browser refuses (no permission, insecure context). */
export async function copyText(text: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    return false;
  }
}

/** A "copied" flag that clears itself. */
export function useCopied(ms = 1600): [boolean, (text: string) => Promise<void>] {
  const [copied, setCopied] = useState(false);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  useEffect(
    () => () => {
      if (timer.current) clearTimeout(timer.current);
    },
    [],
  );
  const copy = async (text: string) => {
    if (!(await copyText(text))) return;
    setCopied(true);
    if (timer.current) clearTimeout(timer.current);
    timer.current = setTimeout(() => setCopied(false), ms);
  };
  return [copied, copy];
}

export function CodeBlock({ code, lang, copy }: { code: string; lang: string | null; copy: Copy }) {
  const [copied, doCopy] = useCopied();
  return (
    <figure className="border-border bg-surface-2 m-0 overflow-hidden rounded-md border">
      <figcaption className="border-border flex items-center justify-between gap-2 border-b px-3 py-1">
        <span className="data-mono text-fg-muted text-[0.625rem] uppercase tracking-[1.5px]">
          {lang ?? ''}
        </span>
        <button
          type="button"
          onClick={() => void doCopy(code)}
          aria-label={copied ? copy.copyCodeDone : copy.copyCode}
          className="text-fg-muted hover:text-fg focus-visible:ring-accent inline-flex size-7 items-center justify-center rounded-sm focus-visible:ring-2 focus-visible:outline-none"
        >
          {copied ? (
            <Check aria-hidden="true" className="size-3.5" />
          ) : (
            <CopyIcon aria-hidden="true" className="size-3.5" />
          )}
          <span role="status" className="sr-only">
            {copied ? copy.copyCodeDone : ''}
          </span>
        </button>
      </figcaption>
      {/* Focusable so the keyboard can scroll a long line. */}
      <pre
        // biome-ignore lint/a11y/noNoninteractiveTabindex: a scrollable region must be reachable by keyboard
        tabIndex={0}
        className="focus-visible:ring-accent m-0 overflow-x-auto p-3 font-mono text-[0.8125rem] leading-relaxed focus-visible:ring-2 focus-visible:outline-none"
      >
        <code>{code}</code>
      </pre>
    </figure>
  );
}

/** The `renderCode` the rich-text renderer takes, bound to the catalogue. */
export function codeRenderer(copy: Copy) {
  return (code: string, lang: string | null, key: number): ReactNode => (
    <CodeBlock key={key} code={code} lang={lang} copy={copy} />
  );
}
