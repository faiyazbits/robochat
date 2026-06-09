import { Component, computed, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ChatStreamService } from './chat-stream.service';
import { IdentityService } from './identity.service';
import { UploadService } from './upload.service';
import type { AgentStateLabel, ChatMessage, ChatStatus } from './chat.types';
import { STARTER_QUESTIONS } from './starter-questions';

/** The tool-invocation chip state surfaced by `tool_started` / `tool_result`. */
interface ToolState {
  tool: string;
  status: 'running' | 'ok' | 'failed';
  summary?: string;
}

/** Per-file upload state for a screenshot picked in the composer. */
interface PendingAttachment {
  id: number;
  name: string;
  status: 'uploading' | 'done' | 'failed';
  key?: string;
}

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

        @if (toolState(); as tool) {
          <div
            class="tool-state"
            [class.tool-state--ok]="tool.status === 'ok'"
            [class.tool-state--failed]="tool.status === 'failed'"
            role="status"
          >
            @if (tool.tool === 'submit_feedback') {
              @if (tool.status === 'running') {
                Sending your feedback…
              } @else if (tool.status === 'ok') {
                Feedback received{{ tool.summary ? ' — ' + tool.summary : '' }}
              } @else {
                Couldn't send the feedback{{ tool.summary ? ' — ' + tool.summary : '' }}
              }
            } @else {
              @if (tool.status === 'running') {
                Filing your issue…
              } @else if (tool.status === 'ok') {
                Issue filed{{ tool.summary ? ' — ' + tool.summary : '' }}
              } @else {
                Couldn't file the issue{{ tool.summary ? ' — ' + tool.summary : '' }}
              }
            }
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
        @if (pendingAttachments().length > 0) {
          <ul class="attachments">
            @for (attachment of pendingAttachments(); track attachment.id) {
              <li
                class="attachment"
                [class.attachment--failed]="attachment.status === 'failed'"
              >
                <span class="attachment__name">{{ attachment.name }}</span>
                <span class="attachment__status">
                  @switch (attachment.status) {
                    @case ('uploading') {
                      uploading…
                    }
                    @case ('done') {
                      ✓
                    }
                    @case ('failed') {
                      failed
                    }
                  }
                </span>
                <button
                  type="button"
                  class="attachment__remove"
                  aria-label="Remove attachment"
                  (click)="removeAttachment(attachment.id)"
                >
                  ×
                </button>
              </li>
            }
          </ul>
        }
        <div class="composer__row">
          <button
            type="button"
            class="attach"
            aria-label="Attach screenshot"
            (click)="fileInput.click()"
          >
            📎
          </button>
          <input
            #fileInput
            type="file"
            accept="image/*"
            multiple
            hidden
            (change)="onFilesSelected($event)"
          />
          <input
            type="text"
            name="draft"
            placeholder="Ask about Robogebra…"
            [(ngModel)]="draftModel"
            [disabled]="status() === 'streaming'"
          />
          <button type="submit" [disabled]="!canSend()">Send</button>
        </div>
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
      .tool-state {
        padding: 0.375rem 0.625rem;
        border-radius: 0.5rem;
        background: #e8f0fe;
        color: #1a73e8;
        font-size: 0.85rem;
        align-self: flex-start;
      }
      .tool-state--ok {
        background: #e6f4ea;
        color: #1a73e8;
      }
      .tool-state--failed {
        background: #fce8e6;
        color: #c5221f;
      }
      .error {
        padding: 0.5rem 0.75rem;
        border-radius: 0.5rem;
        background: #fce8e6;
        color: #c5221f;
      }
      .composer {
        display: flex;
        flex-direction: column;
        gap: 0.5rem;
        padding: 0.75rem;
        border-top: 1px solid #eee;
      }
      .composer__row {
        display: flex;
        gap: 0.5rem;
      }
      .composer input[type='text'] {
        flex: 1;
        padding: 0.5rem;
        border: 1px solid #d0d0d0;
        border-radius: 0.5rem;
      }
      .attach {
        padding: 0.5rem 0.625rem;
        border: 1px solid #d0d0d0;
        border-radius: 0.5rem;
        background: #f7f7f7;
        cursor: pointer;
        line-height: 1;
      }
      .attachments {
        list-style: none;
        margin: 0;
        padding: 0;
        display: flex;
        flex-wrap: wrap;
        gap: 0.375rem;
      }
      .attachment {
        display: flex;
        align-items: center;
        gap: 0.375rem;
        padding: 0.25rem 0.5rem;
        border-radius: 0.5rem;
        background: #e8f0fe;
        color: #1a73e8;
        font-size: 0.8rem;
        max-width: 100%;
      }
      .attachment--failed {
        background: #fce8e6;
        color: #c5221f;
      }
      .attachment__name {
        overflow: hidden;
        text-overflow: ellipsis;
        white-space: nowrap;
        max-width: 10rem;
      }
      .attachment__status {
        opacity: 0.8;
      }
      .attachment__remove {
        border: none;
        background: transparent;
        color: inherit;
        cursor: pointer;
        font-size: 1rem;
        line-height: 1;
        padding: 0;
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
  private readonly uploads = inject(UploadService);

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

  /**
   * The live tool-invocation chip: `running` while the issue is being filed,
   * resolving to `ok`/`failed` with a summary on the `tool_result`. `null` when
   * no tool ran this turn. Cleared on the next {@link send}.
   */
  protected readonly toolState = signal<ToolState | null>(null);

  /**
   * Screenshots picked in the composer, each tracked through its own upload
   * lifecycle. The `done` entries' keys ride along on the next {@link send}.
   */
  protected readonly pendingAttachments = signal<PendingAttachment[]>([]);
  private attachmentSeq = 0;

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

  /** Handle files chosen via the hidden picker: upload and track each one. */
  protected onFilesSelected(event: Event): void {
    const input = event.target as HTMLInputElement;
    const files = Array.from(input.files ?? []);
    // Reset so re-picking the same file re-fires `change`.
    input.value = '';
    if (files.length > 0) {
      void this.attach(files);
    }
  }

  /** Drop a pending attachment before it's sent. */
  protected removeAttachment(id: number): void {
    this.pendingAttachments.update((list) => list.filter((a) => a.id !== id));
  }

  /**
   * Push each file as `uploading`, upload them, then flip each entry to `done`
   * (storing its object key) or `failed`. Per-file state drives the chips.
   */
  private async attach(files: File[]): Promise<void> {
    const entries: PendingAttachment[] = files.map((file) => ({
      id: ++this.attachmentSeq,
      name: file.name,
      status: 'uploading',
    }));
    this.pendingAttachments.update((list) => [...list, ...entries]);

    try {
      const uploaded = await this.uploads.upload(files);
      this.pendingAttachments.update((list) =>
        list.map((a) => {
          const idx = entries.findIndex((e) => e.id === a.id);
          if (idx === -1) {
            return a;
          }
          const result = uploaded[idx];
          return result
            ? { ...a, status: 'done', key: result.key }
            : { ...a, status: 'failed' };
        }),
      );
    } catch {
      const ids = new Set(entries.map((e) => e.id));
      this.pendingAttachments.update((list) =>
        list.map((a) => (ids.has(a.id) ? { ...a, status: 'failed' } : a)),
      );
    }
  }

  async send(text: string): Promise<void> {
    this.errorMessage.set(null);
    this.agentState.set(null);
    this.tokensReceived.set(false);
    this.toolState.set(null);
    // Only successfully-uploaded screenshots carry keys onto the turn.
    const screenshotKeys = this.pendingAttachments()
      .filter((a) => a.status === 'done' && a.key)
      .map((a) => a.key as string);
    this.pendingAttachments.set([]);
    this.messages.update((list) => [
      ...list,
      { role: 'user', text },
      { role: 'assistant', text: '' },
    ]);
    this.status.set('streaming');

    try {
      for await (const event of this.stream.stream(text, screenshotKeys)) {
        switch (event.type) {
          case 'agent_state':
            this.agentState.set(event.state);
            break;
          case 'token':
            this.appendToAssistant(event.value);
            break;
          case 'tool_started':
            this.agentState.set('running_tool');
            this.toolState.set({ tool: event.tool, status: 'running' });
            break;
          case 'tool_result':
            this.toolState.set({
              tool: event.tool,
              status: event.ok ? 'ok' : 'failed',
              summary: event.summary,
            });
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
