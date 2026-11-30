// SPDX-License-Identifier: AGPL-3.0-or-later
// "Copy for Claude": the one interactive piece of the stage screen.
import { Copy } from 'lucide-react';
import { useState } from 'react';

interface Props {
  text: string;
  labels: { button: string; copied: string; failed: string };
}

export default function CopyPrompt({ text, labels }: Props) {
  const [state, setState] = useState<'idle' | 'copied' | 'failed'>('idle');
  async function copy() {
    try {
      await navigator.clipboard.writeText(text);
      setState('copied');
    } catch {
      setState('failed');
    }
    setTimeout(() => setState('idle'), 2000);
  }
  const label =
    state === 'copied' ? labels.copied : state === 'failed' ? labels.failed : labels.button;
  return (
    <button
      type="button"
      onClick={copy}
      className="border-control-border hover:bg-surface-2 inline-flex h-10 items-center gap-2 rounded-md border px-4 text-sm"
    >
      <Copy className="size-4" aria-hidden="true" />
      <span aria-live="polite">{label}</span>
    </button>
  );
}
