// SPDX-License-Identifier: AGPL-3.0-or-later
// E93a · The three ways to start when the workspace has no projects. The cards sit in a row only
// when the page container is wide (`@3xl`); narrower they stack. The template path is a plain link;
// the example is restored through the v0 importer, and «Cuéntaselo al asistente» opens the
// new-project screen on its sentence box: nothing is created until the sentence is sent (the canvas,
// which it needs, is desktop only, so that card only shows from `@xl`).
import { ArrowRight, Compass, LayoutTemplate, Sparkles } from 'lucide-react';
import { useState } from 'react';
import { ApiError, browserApi } from '../../lib/api.ts';
import { attachExampleVignettes } from '../../lib/exampleAssets.ts';
import { EXAMPLE_PROJECT } from '../../lib/exampleProject.ts';
import { applyExampleShootDay } from '../../lib/exampleShootDay.ts';
import type { Messages } from '../../lib/i18n/index.ts';
import { cn } from '../../lib/utils.ts';
import { Button } from '../ui/button.tsx';

export type WelcomeCopy = Pick<Messages, 'onboarding' | 'errors'>;

export default function WelcomePaths({ copy }: { copy: WelcomeCopy }) {
  const t = copy.onboarding.welcome;
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function openExample() {
    setBusy(true);
    setError(null);
    try {
      const api = browserApi();
      const project = await api.importV0(EXAMPLE_PROJECT);
      // Best effort and never throws: the project exists now, so we open it either way.
      await attachExampleVignettes(api, project.slug);
      await applyExampleShootDay(api, project.slug);
      window.location.assign(`/p/${encodeURIComponent(project.slug)}`);
    } catch (caught) {
      const kind = caught instanceof ApiError ? caught.kind : 'unknown';
      setError(copy.errors[kind] ?? t.failed);
      setBusy(false);
    }
  }

  const card = 'bg-surface flex flex-col gap-3 rounded-lg border p-5';
  const icon = 'flex size-10 items-center justify-center rounded-full bg-surface-2';

  return (
    <div>
      <div className="grid gap-4 @3xl:grid-cols-3">
        <section className={cn(card, 'border-accent border-2')}>
          <span className={cn(icon, 'bg-accent-soft text-accent')}>
            <LayoutTemplate className="size-5" aria-hidden="true" />
          </span>
          <p className="label-mono text-[0.625rem]">{t.paths.template.eyebrow}</p>
          <h2 className="font-display text-xl">{t.paths.template.title}</h2>
          <p className="text-fg-muted text-sm leading-relaxed">{t.paths.template.body}</p>
          <Button asChild className="mt-auto w-fit self-start">
            <a href="/nuevo">
              <ArrowRight aria-hidden="true" />
              {t.paths.template.action}
            </a>
          </Button>
        </section>

        <section className={cn(card, 'border-border')}>
          <span className={icon}>
            <Compass className="size-5" aria-hidden="true" />
          </span>
          <p className="label-mono text-[0.625rem]">{t.paths.example.eyebrow}</p>
          <h2 className="font-display text-xl">{t.paths.example.title}</h2>
          <p className="text-fg-muted text-sm leading-relaxed">{t.paths.example.body}</p>
          <Button
            variant="outline"
            className="mt-auto w-fit self-start"
            disabled={busy}
            onClick={openExample}
          >
            <ArrowRight aria-hidden="true" />
            {busy ? t.paths.example.opening : t.paths.example.action}
          </Button>
        </section>

        <section className={cn(card, 'border-border hidden @xl:flex')}>
          <span className={icon}>
            <Sparkles className="size-5" aria-hidden="true" />
          </span>
          <p className="label-mono text-[0.625rem]">{t.paths.assistant.eyebrow}</p>
          <h2 className="font-display text-xl">{t.paths.assistant.title}</h2>
          <p className="text-fg-muted text-sm leading-relaxed">{t.paths.assistant.body}</p>
          <Button variant="outline" asChild className="mt-auto w-fit self-start">
            <a href="/nuevo?modo=frase">
              <ArrowRight aria-hidden="true" />
              {t.paths.assistant.action}
            </a>
          </Button>
        </section>
      </div>
      {error && (
        <p role="alert" className="text-destructive mt-3 text-sm">
          {error}
        </p>
      )}
    </div>
  );
}
