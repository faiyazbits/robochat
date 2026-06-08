import type { AgentStateLabel } from '@robochat/shared-types';

/** A single turn in the conversation surface. */
export interface ChatMessage {
  role: 'user' | 'assistant';
  text: string;
}

/** The chat panel's lifecycle state. */
export type ChatStatus = 'idle' | 'streaming' | 'error';

/**
 * The live agent-state label (e.g. `retrieving`, `thinking`). Orthogonal to
 * {@link ChatStatus}: a turn can be `streaming` *and* `retrieving` at once.
 * Re-exported from the shared protocol so the panel imports one local type.
 */
export type { AgentStateLabel };
