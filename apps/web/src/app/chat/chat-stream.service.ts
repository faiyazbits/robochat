import { Injectable, inject } from '@angular/core';
import type { ServerSentEvent } from '@robochat/shared-types';
import { FETCH, ROBOCHAT_CONFIG } from './config';
import { IdentityService } from './identity.service';
import { parseSse } from './sse-parser';

/**
 * Streams a chat turn from the backend `POST /chat` SSE endpoint.
 *
 * Native `EventSource` can't be used here: the endpoint is a POST requiring an
 * `Authorization: Bearer` header. So we drive `fetch()` + `ReadableStream` and
 * delegate frame parsing to `parseSse`. Non-OK responses (e.g. a 401) surface
 * as a synthetic `error` event so the UI shows the error state uniformly.
 */
@Injectable({ providedIn: 'root' })
export class ChatStreamService {
  private readonly config = inject(ROBOCHAT_CONFIG);
  private readonly fetchFn = inject(FETCH);
  private readonly identity = inject(IdentityService);

  async *stream(
    message: string,
    screenshotKeys: string[] = [],
  ): AsyncGenerator<ServerSentEvent> {
    const controller = new AbortController();
    try {
      const token = await this.identity.token();
      const response = await this.fetchFn(`${this.config.apiBaseUrl}/chat`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          Authorization: `Bearer ${token}`,
        },
        body: JSON.stringify({ message, screenshot_keys: screenshotKeys }),
        signal: controller.signal,
      });

      if (!response.ok || !response.body) {
        yield {
          type: 'error',
          code: `http_${response.status}`,
          message: `Request failed with status ${response.status}`,
        };
        return;
      }

      yield* parseSse(response.body);
    } finally {
      controller.abort();
    }
  }
}
