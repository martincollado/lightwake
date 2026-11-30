// SPDX-License-Identifier: AGPL-3.0-or-later
// One status line for the gear forms: an alert for errors, a polite status otherwise.
export interface FeedbackMessage {
  tone: 'ok' | 'error';
  text: string;
}

export function Feedback({ message }: { message: FeedbackMessage | null }) {
  if (!message) return null;
  return (
    <p
      role={message.tone === 'error' ? 'alert' : 'status'}
      className={message.tone === 'error' ? 'text-sm text-destructive' : 'text-sm text-ok'}
    >
      {message.text}
    </p>
  );
}
