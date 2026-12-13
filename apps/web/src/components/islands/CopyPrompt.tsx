// SPDX-License-Identifier: AGPL-3.0-or-later
// "Copy for Claude": the one interactive piece of the stage screen.
import { CopyButton } from '../ui/copy-button.tsx';

interface Props {
  text: string;
  labels: { button: string; copied: string; failed: string };
}

export default function CopyPrompt({ text, labels }: Props) {
  return (
    <CopyButton
      value={text}
      label={labels.button}
      copiedLabel={labels.copied}
      failedLabel={labels.failed}
      revealOnError
    />
  );
}
