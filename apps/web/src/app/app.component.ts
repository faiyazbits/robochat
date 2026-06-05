import { Component } from '@angular/core';
import { RouterOutlet } from '@angular/router';
import type { ServerSentEvent } from '@robochat/shared-types';

@Component({
  selector: 'app-root',
  imports: [RouterOutlet],
  templateUrl: './app.component.html',
  styleUrl: './app.component.css',
})
export class AppComponent {
  title = 'web';

  // Smoke check that the shared SSE contract resolves and typechecks here.
  // The streaming client that consumes these events arrives in issue 03.
  protected readonly lastEvent: ServerSentEvent = { type: 'done' };
}
