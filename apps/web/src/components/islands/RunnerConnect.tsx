// SPDX-License-Identifier: AGPL-3.0-or-later
// "Conecta tu Mac": the command that runs on the Mac (rushes, conform, animatic) and, behind
// "¿Primera vez?", how to get there: install uv, connect with a token, find the card folder.
// The host is the page's own origin: the same instance serves the runner (docs/runner.md).
import { Clipboard, ExternalLink, Info } from 'lucide-react';
import { type ReactNode, useEffect, useState } from 'react';
import {
  actionCommand,
  FFMPEG_INSTALL_BREW,
  loginCommand,
  ORIGIN_PLACEHOLDER,
  type RunnerAction,
  runnerCopy,
  TOKENS_PATH,
  UV_DOCS_URL,
  UV_INSTALL_BREW,
  UV_INSTALL_SCRIPT,
} from '../../lib/runner.ts';
import { Button } from '../ui/button.tsx';
import { Input, Label } from '../ui/input.tsx';

type Copy = ReturnType<typeof runnerCopy>;

/** The page's own origin, known only in the browser. */
function useOrigin(): string {
  const [origin, setOrigin] = useState('');
  useEffect(() => setOrigin(window.location.origin), []);
  return origin || ORIGIN_PLACEHOLDER;
}

/** A shell command with its own copy button. `hint` is a muted placeholder shown after it only. */
function CommandBox({
  text,
  hint,
  copy,
  label,
}: {
  text: string;
  hint?: string;
  copy: Copy;
  label?: string;
}) {
  const [state, setState] = useState<'ok' | 'error' | null>(null);
  async function onCopy() {
    try {
      await navigator.clipboard.writeText(text);
      setState('ok');
    } catch {
      setState('error');
    }
  }
  return (
    <div>
      <div className="border-control-border bg-surface-2 flex items-start gap-2 rounded-md border p-2">
        <code className="min-w-0 flex-1 font-mono text-[0.8125rem] break-all whitespace-pre-wrap">
          {text}
          {hint ? <span className="text-fg-muted">{hint}</span> : null}
        </code>
        <Button
          variant="outline"
          size="sm"
          onClick={onCopy}
          aria-label={label ? `${copy.copy}: ${label}` : undefined}
        >
          <Clipboard aria-hidden="true" />
          {copy.copy}
        </Button>
      </div>
      <p aria-live="polite" className="mt-1 min-h-4 text-xs">
        {state === 'ok' ? <span className="text-ok">{copy.copied}</span> : null}
        {state === 'error' ? <span className="text-destructive">{copy.copyFailed}</span> : null}
      </p>
    </div>
  );
}

function Step({ n, title, children }: { n: number; title: string; children: ReactNode }) {
  return (
    <li className="flex gap-3">
      <span className="label-mono text-fg-muted pt-0.5">{n}</span>
      <div className="flex min-w-0 flex-1 flex-col gap-2">
        <h4 className="text-sm font-medium">{title}</h4>
        {children}
      </div>
    </li>
  );
}

export default function RunnerConnect({
  action,
  locale,
  defaultOpen = false,
}: {
  action: RunnerAction;
  locale: 'es' | 'en';
  /** Open the "first time" steps: the empty state, where nothing has reached the Mac yet. */
  defaultOpen?: boolean;
}) {
  const copy = runnerCopy(locale);
  const origin = useOrigin();
  const [folder, setFolder] = useState('');
  const isRushes = action.kind === 'rushes';
  const command = actionCommand(origin, action, folder);
  const what =
    action.kind === 'rushes'
      ? copy.rushesWhat
      : action.kind === 'conform'
        ? copy.conformWhat
        : copy.resolveWhat;

  return (
    <div className="flex w-full flex-col gap-4 text-left">
      <details
        className="border-border bg-surface rounded-md border [&[open]>summary]:border-b"
        open={defaultOpen || undefined}
      >
        <summary className="border-border flex cursor-pointer items-center gap-2 px-3 py-2.5 text-sm font-medium">
          <Info className="text-fg-muted size-4" aria-hidden="true" />
          {copy.firstTime}
        </summary>
        <div className="flex flex-col gap-4 p-3.5">
          <p className="text-fg-muted text-[0.8125rem]">{copy.intro}</p>
          <ol className="flex flex-col gap-5">
            <Step n={1} title={copy.stepInstallTitle}>
              <p className="text-fg-muted text-[0.8125rem]">{copy.openTerminal}</p>
              <p className="text-fg-muted text-[0.8125rem]">{copy.stepInstallBody}</p>
              <CommandBox text={UV_INSTALL_SCRIPT} copy={copy} label={copy.stepInstallTitle} />
              <p className="text-fg-muted -mt-1 text-xs">{copy.stepInstallAlt}</p>
              <CommandBox text={UV_INSTALL_BREW} copy={copy} label={copy.stepInstallAlt} />
              <a
                href={UV_DOCS_URL}
                target="_blank"
                rel="noreferrer"
                className="text-fg inline-flex items-center gap-1 text-xs underline"
              >
                {copy.stepInstallDocs}
                <ExternalLink className="size-3" aria-hidden="true" />
              </a>
              {isRushes ? (
                <>
                  <p className="text-fg-muted text-[0.8125rem]">{copy.stepFfmpegBody}</p>
                  <CommandBox text={FFMPEG_INSTALL_BREW} copy={copy} label="ffmpeg" />
                </>
              ) : null}
            </Step>
            <Step n={2} title={copy.stepConnectTitle}>
              <p className="text-fg-muted text-[0.8125rem]">
                {copy.stepConnectToken}{' '}
                <a href={TOKENS_PATH} className="text-fg underline">
                  {copy.stepConnectTokenLink}
                </a>{' '}
                {copy.stepConnectTokenAfter}
              </p>
              <CommandBox text={loginCommand(origin)} copy={copy} label={copy.stepConnectTitle} />
              <p className="text-fg-muted text-xs">{copy.stepConnectHidden}</p>
            </Step>
            {isRushes ? (
              <Step n={3} title={copy.stepFolderTitle}>
                <p className="text-fg-muted text-[0.8125rem]">{copy.stepFolderBody}</p>
                <p className="text-fg-muted text-[0.8125rem]">{copy.stepFolderWhere}</p>
                <p className="text-fg-muted text-[0.8125rem]">{copy.stepFolderDrag}</p>
              </Step>
            ) : null}
          </ol>
        </div>
      </details>

      <section aria-label={copy.runTitle} className="flex flex-col gap-2.5">
        <h3 className="label-mono">{copy.runTitle}</h3>
        <p className="text-fg-muted text-[0.8125rem]">
          {what} {copy.runWhere}
        </p>
        {isRushes ? (
          <div>
            <Label htmlFor="runner-folder">{copy.folderLabel}</Label>
            <Input
              id="runner-folder"
              value={folder}
              onChange={(e) => setFolder(e.target.value)}
              placeholder={copy.folderPlaceholder}
              autoComplete="off"
              spellCheck={false}
              className="font-mono text-[0.8125rem]"
            />
            <p className="text-fg-muted mt-1 text-xs">{copy.folderHint}</p>
          </div>
        ) : null}
        <CommandBox
          text={command}
          hint={isRushes && !folder.trim() ? copy.folderToken : undefined}
          copy={copy}
          label={copy.copyCommand}
        />
        <p className="text-fg-muted text-xs">
          <strong className="text-fg font-medium">{copy.executeTitle}.</strong> {copy.executeBody}{' '}
          {copy.upToDate}
        </p>
      </section>
    </div>
  );
}
