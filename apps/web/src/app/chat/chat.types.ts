/** A single turn in the conversation surface. */
export interface ChatMessage {
  role: 'user' | 'assistant';
  text: string;
}

/** The chat panel's lifecycle state. */
export type ChatStatus = 'idle' | 'streaming' | 'error';
