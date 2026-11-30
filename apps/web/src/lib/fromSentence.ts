// SPDX-License-Identifier: AGPL-3.0-or-later
// E25 · «from one sentence»: the glue between the empty canvas and the assistant. The sentence goes
// to the Writer with the screen context `canvas` (the server sees an empty project and answers with
// the whole structure as ONE proposal); its steps stream back, and the pending proposal is read to
// hand the canvas the board it has to draw. Pure but for the injected client and fetcher.
import type { FromSentenceResult, Proposal, SentenceStep } from '@lightwake/canvas-ui';
import type { AssistantClient } from '../components/assistant/assistantClient.ts';

export const BOARD_SPECIALIST = 'writer' as const;
/** The context of the message: the canvas, nothing selected. Data, never instructions. */
export const BOARD_CONTEXT = { screen: 'canvas' as const, selection: [] };

export interface ProposeBoardArgs {
  client: Pick<AssistantClient, 'send'>;
  slug: string;
  sentence: string;
  locale: string;
  onStep: (step: SentenceStep) => void;
  /** The pending proposals of the project, newest last (`GET /v1/projects/{ref}/proposals`). */
  pending: () => Promise<{ request?: string; proposal: Proposal }[]>;
}

/** Failure of the turn: its code (`cap`, `off`, `unpriced`, `network`, ...). The canvas shows one text. */
export class BoardError extends Error {
  readonly code: string;
  constructor(code: string) {
    super(code);
    this.name = 'BoardError';
    this.code = code;
  }
}

export async function proposeBoard(args: ProposeBoardArgs): Promise<FromSentenceResult> {
  const result = await args.client.send(
    args.slug,
    BOARD_SPECIALIST,
    { text: args.sentence, context: BOARD_CONTEXT, locale: args.locale },
    { onStep: (id, text) => args.onStep({ id, text }) },
  );
  if (!result.ok) throw new BoardError(result.code);
  const { message } = result;
  // A held reply or a question (the sentence said too little) comes without cards.
  if (message.withheld || message.cards.length === 0) {
    return { proposal: null, reply: message.withheld ? '' : message.text };
  }
  const list = await args.pending();
  const mine = [...list].reverse().find((p) => p.request === args.sentence) ?? list.at(-1);
  return { proposal: mine?.proposal ?? null, reply: message.text };
}
