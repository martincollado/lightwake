// SPDX-License-Identifier: AGPL-3.0-or-later
// E61 · Log a maintenance entry (POST gear/{id}/maintenance). The service moves the piece's
// firmware (and its checked date) on a firmware entry and its next service on `next_due_on`.
import { useEffect, useState } from 'react';
import { browserApi } from '../../lib/api.ts';
import { MAINTENANCE_KINDS, type MaintenanceKind } from '../../lib/gear.ts';
import type { Messages } from '../../lib/i18n/index.ts';
import { Feedback, type FeedbackMessage } from '../gear/Feedback.tsx';
import { errorText } from '../gear/gearUi.ts';
import { Button } from '../ui/button.tsx';
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '../ui/dialog.tsx';
import { Input, Label, Select, Textarea } from '../ui/input.tsx';

export type GearMaintenanceCopy = Pick<Messages, 'gear' | 'common' | 'errors'>;

export default function GearMaintenanceDialog({
  open,
  onOpenChange,
  itemId,
  today,
  initialKind,
  copy,
  onLogged,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  itemId: string;
  /** ISO day the form starts on. */
  today: string;
  initialKind: MaintenanceKind;
  copy: GearMaintenanceCopy;
  onLogged: () => void;
}) {
  const t = copy.gear.maintenance;
  const [kind, setKind] = useState<MaintenanceKind>(initialKind);
  const [doneOn, setDoneOn] = useState(today);
  const [firmware, setFirmware] = useState('');
  const [nextDue, setNextDue] = useState('');
  const [note, setNote] = useState('');
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<FeedbackMessage | null>(null);

  useEffect(() => {
    if (open) {
      setKind(initialKind);
      setMessage(null);
    }
  }, [open, initialKind]);

  async function submit(event: React.SyntheticEvent) {
    event.preventDefault();
    setBusy(true);
    setMessage(null);
    try {
      await browserApi().addGearMaintenance(itemId, {
        kind,
        done_on: doneOn,
        firmware_version: kind === 'firmware' && firmware.trim() ? firmware.trim() : null,
        next_due_on: nextDue || null,
        note: note.trim() ? note.trim() : null,
      });
      setFirmware('');
      setNextDue('');
      setNote('');
      onOpenChange(false);
      onLogged();
    } catch (error) {
      setMessage({ tone: 'error', text: errorText(copy.errors, error, t.failed) });
    } finally {
      setBusy(false);
    }
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent closeLabel={copy.common.close}>
        <DialogTitle>{t.title}</DialogTitle>
        <DialogDescription>{t.body}</DialogDescription>
        <form onSubmit={submit} className="mt-5 flex flex-col gap-4">
          <div className="grid gap-4 sm:grid-cols-2">
            <div>
              <Label htmlFor="mt-kind">{t.kind}</Label>
              <Select
                id="mt-kind"
                value={kind}
                onChange={(e) => setKind(e.target.value as MaintenanceKind)}
              >
                {MAINTENANCE_KINDS.map((value) => (
                  <option key={value} value={value}>
                    {copy.gear.maintenanceKind[value]}
                  </option>
                ))}
              </Select>
            </div>
            <div>
              <Label htmlFor="mt-done">{t.doneOn}</Label>
              <Input
                id="mt-done"
                type="date"
                required
                value={doneOn}
                onChange={(e) => setDoneOn(e.target.value)}
              />
            </div>
            {kind === 'firmware' ? (
              <div>
                <Label htmlFor="mt-fw">{t.firmware}</Label>
                <Input
                  id="mt-fw"
                  autoComplete="off"
                  value={firmware}
                  onChange={(e) => setFirmware(e.target.value)}
                />
              </div>
            ) : null}
            <div>
              <Label htmlFor="mt-next">{t.nextDue}</Label>
              <Input
                id="mt-next"
                type="date"
                value={nextDue}
                onChange={(e) => setNextDue(e.target.value)}
              />
            </div>
          </div>
          <div>
            <Label htmlFor="mt-note">{t.note}</Label>
            <Textarea id="mt-note" value={note} onChange={(e) => setNote(e.target.value)} />
          </div>
          <Feedback message={message} />
          <div className="flex justify-end gap-2">
            <Button type="button" variant="ghost" onClick={() => onOpenChange(false)}>
              {copy.common.cancel}
            </Button>
            <Button type="submit" disabled={busy || doneOn === ''}>
              {busy ? t.saving : t.save}
            </Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}
