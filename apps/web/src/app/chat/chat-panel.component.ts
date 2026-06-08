import { Component, computed, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ChatStreamService } from './chat-stream.service';
import { IdentityService } from './identity.service';
import type { AgentStateLabel, ChatMessage, ChatStatus } from './chat.types';
import { STARTER_QUESTIONS } from './starter-questions';

/**
 * The conversation surface: starter questions, the message list, a loading
 * indicator while streaming, an error banner, and the composer. Renders
 * streamed tokens token-by-token by appending to the trailing assistant
 * message.
 */
@Component({
  selector: 'app-chat-panel',
  imports: [FormsModule],
  template: `
    <section class="panel">
      <header class="panel__header">Robochat</header>

      <div class="panel__body">
        @if (showStarters()) {
          <ul class="starters">
            @for (question of starterQuestions; track question) {
              <li>
                <button type="button" class="starter" (click)="send(question)">
                  {{ question }}
                </button>
              </li>
            }
          </ul>
        }

        @for (message of messages(); track $index) {
          <div class="message" [class.message--user]="message.role === 'user'">
            {{ message.text }}
          </div>
        }

        @if (agentState() && !tokensReceived()) {
          <div class="agent-state" role="status">
            {{ agentState() === 'retrieving' ? 'Retrieving from docs…' : 'Thinking…' }}
          </div>
        } @else if (status() === 'streaming') {
          <div class="loading" role="status">…</div>
        }

        @if (status() === 'error') {
          <div class="error" role="alert">{{ errorMessage() }}</div>
        }
      </div>

      <form class="composer" (ngSubmit)="onSubmit()">
        <input
          type="text"
          name="draft"
          placeholder="Ask about Robogebra…"
          [(ngModel)]="draftModel"
          [disabled]="status() === 'streaming'"
        />
        <button type="submit" [disabled]="!canSend()">Send</button>
      </form>
    </section>
  `,
  styles: [
    `
      .panel {
        display: flex;
        flex-direction: column;
        width: 22rem;
        height: 32rem;
        background: #fff;
        border: 1px solid #d0d0d0;
        border-radius: 0.75rem;
        overflow: hidden;
        font-family: system-ui, sans-serif;
      }
      .panel__header {
        padding: 0.75rem 1rem;
        font-weight: 600;
        background: #1a73e8;
        color: #fff;
      }
      .panel__body {
        flex: 1;
        overflow-y: auto;
        padding: 0.75rem;
        display: flex;
        flex-direction: column;
        gap: 0.5rem;
      }
      .starters {
        list-style: none;
        margin: 0;
        padding: 0;
        display: flex;
        flex-direction: column;
        gap: 0.5rem;
      }
      .starter {
        width: 100%;
        text-align: left;
        padding: 0.5rem 0.75rem;
        border: 1px solid #d0d0d0;
        border-radius: 0.5rem;
        background: #f7f7f7;
        cursor: pointer;
      }
      .message {
        padding: 0.5rem 0.75rem;
        border-radius: 0.5rem;
        background: #f1f3f4;
        white-space: pre-wrap;
        align-self: flex-start;
      }
      .message--user {
        background: #d2e3fc;
        align-self: flex-end;
      }
      .loading {
        color: #777;
      }
      .agent-state {
        color: #777;
        font-style: italic;
      }
      .error {
        padding: 0.5rem 0.75rem;
        border-radius: 0.5rem;
        background: #fce8e6;
        color: #c5221f;
      }
      .composer {
        display: flex;
        gap: 0.5rem;
        padding: 0.75rem;
        border-top: 1px solid #eee;
      }
      .composer input {
        flex: 1;
        padding: 0.5rem;
        border: 1px solid #d0d0d0;
        border-radius: 0.5rem;
      }
      .composer button {
        padding: 0.5rem 1rem;
        border: none;
        border-radius: 0.5rem;
        background: #1a73e8;
        color: #fff;
        cursor: pointer;
      }
      .composer button:disabled {
        opacity: 0.5;
        cursor: default;
      }
    `,
  ],
})
export class ChatPanelComponent {
  private readonly stream = inject(ChatStreamService);
  private readonly identity = inject(IdentityService);

  protected readonly starterQuestions = STARTER_QUESTIONS;

  protected readonly messages = signal<ChatMessage[]>([]);
  protected readonly status = signal<ChatStatus>('idle');
  protected readonly errorMessage = signal<string | null>(null);
  protected readonly draft = signal('');

  /**
   * The live agent-state chip label. Orthogonal to {@link status}: it shows
   * "Retrieving from docs…" / "Thinking…" before the first token, then clears.
   */
  protected readonly agentState = signal<AgentStateLabel | null>(null);
  /** Flipped true once the first token lands, which hides the chip. */
  private readonly tokensReceived = signal(false);

  protected readonly showStarters = computed(() => this.messages().length === 0);

  /** Whether sending is currently permitted. */
  protected readonly canSend = computed(
    () =>
      this.status() !== 'streaming' &&
      this.identity.username().trim().length > 0 &&
      this.draft().trim().length > 0,
  );

  /** Two-way binding bridge for the draft input. */
  protected get draftModel(): string {
    return this.draft();
  }
  protected set draftModel(value: string) {
    this.draft.set(value);
  }

  protected onSubmit(): void {
    const text = this.draft().trim();
    if (!text || this.status() === 'streaming' || !this.identity.username().trim()) {
      return;
    }
    this.draft.set('');
    void this.send(text);
  }

  async send(text: string): Promise<void> {
    this.errorMessage.set(null);
    this.agentState.set(null);
    this.tokensReceived.set(false);
    this.messages.update((list) => [
      ...list,
      { role: 'user', text },
      { role: 'assistant', text: '' },
    ]);
    this.status.set('streaming');

    try {
      for await (const event of this.stream.stream(text)) {
        switch (event.type) {
          case 'agent_state':
            this.agentState.set(event.state);
            break;
          case 'token':
            this.appendToAssistant(event.value);
            break;
          case 'error':
            this.agentState.set(null);
            this.status.set('error');
            this.errorMessage.set(event.message);
            return;
          case 'done':
            this.agentState.set(null);
            this.status.set('idle');
            return;
          default:
            // Other protocol events are ignored in this slice.
            break;
        }
      }
      // Stream ended without an explicit `done`.
      if (this.status() === 'streaming') {
        this.status.set('idle');
      }
    } catch {
      this.status.set('error');
      this.errorMessage.set('Something went wrong while contacting Robochat.');
    }
  }

  /** Immutably append text to the trailing assistant message. */
  private appendToAssistant(value: string): void {
    this.tokensReceived.set(true);
    this.messages.update((list) => {
      const next = [...list];
      const last = next[next.length - 1];
      if (last && last.role === 'assistant') {
        next[next.length - 1] = { ...last, text: last.text + value };
      }
      return next;
    });
  }
}
