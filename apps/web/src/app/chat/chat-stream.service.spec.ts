import { TestBed } from '@angular/core/testing';
import type { ServerSentEvent } from '@robochat/shared-types';
import { ChatStreamService } from './chat-stream.service';
import { FETCH, ROBOCHAT_CONFIG } from './config';
import { IdentityService } from './identity.service';

/** Build a Response whose body streams the given SSE frames. */
function sseResponse(frames: string[], init?: ResponseInit): Response {
  const encoder = new TextEncoder();
  const body = new ReadableStream<Uint8Array>({
    start(controller) {
      for (const frame of frames) {
        controller.enqueue(encoder.encode(frame));
      }
      controller.close();
    },
  });
  return new Response(body, init);
}

async function drain(gen: AsyncGenerator<ServerSentEvent>): Promise<ServerSentEvent[]> {
  const events: ServerSentEvent[] = [];
  for await (const event of gen) {
    events.push(event);
  }
  return events;
}

describe('ChatStreamService', () => {
  function setup(fetchFn: typeof fetch) {
    TestBed.configureTestingModule({
      providers: [
        { provide: FETCH, useValue: fetchFn },
        {
          provide: ROBOCHAT_CONFIG,
          useValue: { apiBaseUrl: 'http://test.local', jwtSecret: 'test-secret' },
        },
      ],
    });
    const identity = TestBed.inject(IdentityService);
    identity.setUsername('ada');
    return TestBed.inject(ChatStreamService);
  }

  it('POSTs with the auth header, URL and body, and yields the typed events', async () => {
    const calls: Array<{ url: string; init?: RequestInit }> = [];
    const fakeFetch = ((url: string, init?: RequestInit) => {
      calls.push({ url, init });
      return Promise.resolve(
        sseResponse([
          'data: {"type":"token","value":"hi"}\r\n\r\n',
          'data: {"type":"done"}\r\n\r\n',
        ]),
      );
    }) as unknown as typeof fetch;

    const service = setup(fakeFetch);
    const events = await drain(service.stream('hello'));

    expect(events).toEqual([
      { type: 'token', value: 'hi' },
      { type: 'done' },
    ]);

    expect(calls.length).toBe(1);
    expect(calls[0].url).toBe('http://test.local/chat');
    expect(calls[0].init?.method).toBe('POST');
    const headers = calls[0].init?.headers as Record<string, string>;
    expect(headers['Authorization']).toMatch(/^Bearer .+\..+\..+$/);
    expect(headers['Content-Type']).toBe('application/json');
    expect(calls[0].init?.body).toBe(
      JSON.stringify({ message: 'hello', screenshot_keys: [] }),
    );
  });

  it('includes the screenshot keys in the request body when provided', async () => {
    const calls: Array<{ url: string; init?: RequestInit }> = [];
    const fakeFetch = ((url: string, init?: RequestInit) => {
      calls.push({ url, init });
      return Promise.resolve(sseResponse(['data: {"type":"done"}\r\n\r\n']));
    }) as unknown as typeof fetch;

    const service = setup(fakeFetch);
    await drain(service.stream('hello', ['screenshots/ada/abc-shot.png']));

    expect(calls[0].init?.body).toBe(
      JSON.stringify({
        message: 'hello',
        screenshot_keys: ['screenshots/ada/abc-shot.png'],
      }),
    );
  });

  it('yields a synthetic error event on a non-OK response', async () => {
    const fakeFetch = (() =>
      Promise.resolve(
        sseResponse(['unauthorized'], { status: 401 }),
      )) as unknown as typeof fetch;

    const service = setup(fakeFetch);
    const events = await drain(service.stream('hello'));

    expect(events.length).toBe(1);
    expect(events[0].type).toBe('error');
    expect((events[0] as { code: string }).code).toBe('http_401');
  });
});
