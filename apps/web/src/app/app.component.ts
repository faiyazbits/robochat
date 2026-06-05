import { Component, inject } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ChatWidgetComponent } from './chat/chat-widget.component';
import { IdentityService } from './chat/identity.service';

@Component({
  selector: 'app-root',
  imports: [FormsModule, ChatWidgetComponent],
  templateUrl: './app.component.html',
  styleUrl: './app.component.css',
})
export class AppComponent {
  title = 'web';

  private readonly identity = inject(IdentityService);

  /** Bridges the harness username input to the identity service. */
  protected get username(): string {
    return this.identity.username();
  }
  protected set username(value: string) {
    this.identity.setUsername(value);
  }
}
