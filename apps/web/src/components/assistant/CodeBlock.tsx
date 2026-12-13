// SPDX-License-Identifier: AGPL-3.0-or-later
// A fenced code block of a reply: the language, the code in a scrollable `<pre>` and a button that
// copies it. The code is text (React escapes it); nothing in it is ever run or linked.
import { type ReactNode, useRef } from 'react';
import type { Messages } from '../../lib/i18n/index.ts';
import { CopyButton } from '../ui/copy-button.tsx';

type Copy = Messages['assistant']['chat']['actions'];

export function CodeBlock({ code, lang, copy }: { code: string; lang: string | null; copy: Copy }) {
  const codeRef = useRef<HTMLElement>(null);
  return (
    <figure className="border-border bg-surface-2 m-0 overflow-hidden rounded-md border">
      <figcaption className="border-border flex items-center justify-between gap-2 border-b px-3 py-1">
        <span className="data-mono text-fg-muted text-[0.625rem] uppercase tracking-[1.5px]">
          {lang ?? ''}
        </span>
        <CopyButton
          unstyled
          iconOnly
          iconClassName="size-3.5"
          value={code}
          label={copy.copyCode}
          copiedLabel={copy.copyCodeDone}
          failedLabel={copy.copyByHand}
          source={() => codeRef.current}
          className="text-fg-muted hover:text-fg focus-visible:ring-accent inline-flex size-7 items-center justify-center rounded-sm focus-visible:ring-2 focus-visible:outline-none"
        />
      </figcaption>
      {/* Focusable so the keyboard can scroll a long line. */}
      <pre
        // biome-ignore lint/a11y/noNoninteractiveTabindex: a scrollable region must be reachable by keyboard
        tabIndex={0}
        className="focus-visible:ring-accent m-0 overflow-x-auto p-3 font-mono text-[0.8125rem] leading-relaxed focus-visible:ring-2 focus-visible:outline-none"
      >
        <code ref={codeRef}>{code}</code>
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
