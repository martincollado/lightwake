// SPDX-License-Identifier: AGPL-3.0-or-later
import { useSyncExternalStore } from 'react';
import { type AssistantState, assistant } from './assistantStore.ts';

/** The shared assistant state. The server snapshot is the closed, loading state. */
export function useAssistant(): AssistantState {
  return useSyncExternalStore(
    assistant.subscribe,
    assistant.getSnapshot,
    assistant.getServerSnapshot,
  );
}
