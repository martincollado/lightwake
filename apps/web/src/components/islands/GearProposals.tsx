// SPDX-License-Identifier: AGPL-3.0-or-later
// «Fichas propuestas» on /material (ADR-031 §6 bis): the sheets Claude proposed through the MCP and
// the ones an approved AI search left behind. Nothing is in the catalogue until the owner reviews
// it here with the same panel the add dialog uses.
import { Sparkles } from 'lucide-react';
import { useState } from 'react';
import { browserApi } from '../../lib/api.ts';
import { formatDay } from '../../lib/format.ts';
import { type GearModelSheet, modelCatalogKey, proposalSummary } from '../../lib/gearEnrich.ts';
import { type Locale, type Messages, plural } from '../../lib/i18n/index.ts';
import { CategoryIcon } from '../gear/GearBadges.tsx';
import GearModelReview from '../gear/GearModelReview.tsx';
import { Button } from '../ui/button.tsx';
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '../ui/dialog.tsx';

export type GearProposalsCopy = Pick<Messages, 'gear' | 'common'>;

export default function GearProposals({
  initial,
  locale,
  copy,
}: {
  initial: GearModelSheet[];
  locale: Locale;
  copy: GearProposalsCopy;
}) {
  const g = copy.gear;
  const t = g.proposals;
  const [open, setOpen] = useState<GearModelSheet | null>(null);
  const [changed, setChanged] = useState(false);

  if (initial.length === 0) return null;

  const close = () => {
    setOpen(null);
    // The inventory and the alerts behind this section may have changed.
    if (changed) window.location.reload();
  };

  return (
    <section
      aria-label={plural(locale, t.title, initial.length)}
      className="mb-6 rounded-lg border border-border bg-surface"
    >
      <div className="border-b border-border px-4 py-3">
        <h2 className="label-mono flex items-center gap-2">
          <Sparkles className="size-3.5" aria-hidden="true" />
          {plural(locale, t.title, initial.length)}
        </h2>
        <p className="mt-1 text-sm text-fg-muted">{t.body}</p>
      </div>
      <ul className="divide-y divide-border">
        {initial.map((model) => {
          const sum = proposalSummary(model);
          const origin =
            (g.enrich.review.origin as Record<string, string>)[model.origin] ?? model.origin;
          return (
            <li key={model.id} className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3">
              <span className="flex size-8 shrink-0 items-center justify-center rounded-md bg-surface-2 text-fg-muted">
                <CategoryIcon category={model.category} />
              </span>
              <div className="min-w-0 flex-1 basis-48">
                <p className="truncate text-sm font-medium">{model.name}</p>
                <p className="data-mono truncate text-xs text-fg-muted">
                  {[
                    g.category[model.category],
                    origin,
                    model.searched_at ? formatDay(locale, model.searched_at.slice(0, 10)) : '',
                  ]
                    .filter(Boolean)
                    .join(' · ')}
                </p>
              </div>
              <p className="data-mono text-xs text-fg-muted">
                {plural(locale, t.fields, sum.fields)}
                {sum.red > 0 ? (
                  <span className="text-destructive"> · {plural(locale, t.red, sum.red)}</span>
                ) : null}
              </p>
              <Button type="button" variant="outline" size="sm" onClick={() => setOpen(model)}>
                {t.review}
              </Button>
            </li>
          );
        })}
      </ul>

      <Dialog open={open !== null} onOpenChange={(next) => !next && close()}>
        <DialogContent
          closeLabel={copy.common.close}
          className="max-h-[90dvh] max-w-3xl overflow-y-auto"
        >
          <DialogTitle>{t.dialogTitle}</DialogTitle>
          <DialogDescription>{open?.name}</DialogDescription>
          {open ? (
            <div className="mt-4">
              <GearModelReview
                model={open}
                gear={g}
                locale={locale}
                noValue={copy.common.noValue}
                withAdd
                onDone={async (accepted, add) => {
                  setChanged(true);
                  if (add) {
                    await browserApi().createGearFromCatalog({
                      catalog_key: modelCatalogKey(accepted.id),
                      quantity: 1,
                    });
                  }
                  window.location.reload();
                }}
                onRejected={() => {
                  setChanged(true);
                  close();
                }}
              />
            </div>
          ) : null}
        </DialogContent>
      </Dialog>
    </section>
  );
}
