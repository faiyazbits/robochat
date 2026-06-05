import { Component, signal } from '@angular/core';
import { ChatPanelComponent } from './chat-panel.component';

/**
 * The embeddable launcher: a round bubble fixed bottom-right that toggles the
 * chat panel open and closed.
 */
@Component({
  selector: 'app-chat-widget',
  imports: [ChatPanelComponent],
  template: `
    <div class="widget">
      @if (isOpen()) {
        <app-chat-panel />
      }
      <button
        type="button"
        class="bubble"
        [attr.aria-label]="isOpen() ? 'Close chat' : 'Open chat'"
        (click)="toggle()"
      >
        {{ isOpen() ? '✕' : '💬' }}
      </button>
    </div>
  `,
  styles: [
    `
      .widget {
        position: fixed;
        right: 1.5rem;
        bottom: 1.5rem;
        display: flex;
        flex-direction: column;
        align-items: flex-end;
        gap: 0.75rem;
        z-index: 1000;
      }
      .bubble {
        width: 3.5rem;
        height: 3.5rem;
        border-radius: 50%;
        border: none;
        background: #1a73e8;
        color: #fff;
        font-size: 1.5rem;
        cursor: pointer;
        box-shadow: 0 2px 8px rgba(0, 0, 0, 0.25);
        align-self: flex-end;
      }
    `,
  ],
})
export class ChatWidgetComponent {
  protected readonly isOpen = signal(false);

  protected toggle(): void {
    this.isOpen.update((open) => !open);
  }
}
