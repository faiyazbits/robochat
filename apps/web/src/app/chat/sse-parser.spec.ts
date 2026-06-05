import type { ServerSentEvent } from '@robochat/shared-types';
import { parseSse } from './sse-parser';

/** Build a ReadableStream that emits each string as a UTF-8 chunk. */
function streamOf(chunks: string[]): ReadableStream<Uint8Array> {
  const encoder = new TextEncoder();
  return new ReadableStream({
    start(controller) {
      for (const chunk of chunks) {
        controller.enqueue(encoder.encode(chunk));
      }
      controller.close();
    },
  });
}

async function collect(body: ReadableStream<Uint8Array>): Promise<ServerSentEvent[]> {
  const events: ServerSentEvent[] = [];
  for await (const event of parseSse(body)) {
    events.push(event);
  }
  return events;
}

describe('parseSse', () => {
  it('yields the ordered typed events from clean frames', async () => {
    const events = await collect(
      streamOf([
        'data: {"type":"token","value":"Hello "}\n\n',
        'data: {"type":"token","value":"world"}\n\n',
        'data: {"type":"done"}\n\n',
      ]),
    );

    expect(events).toEqual([
      { type: 'token', value: 'Hello ' },
      { type: 'token', value: 'world' },
      { type: 'done' },
    ]);
  });

  it('reassembles a frame split mid-data-line across chunks', async () => {
    const events = await collect(
      streamOf([
        'data: {"type":"to',
        'ken","value":"split"}\n\n',
        'data: {"type":"done"}\n\n',
      ]),
    );

    expect(events).toEqual([
      { type: 'token', value: 'split' },
      { type: 'done' },
    ]);
  });

  it('parses CRLF-delimited frames (the real sse-starlette wire format)', async () => {
    const events = await collect(
      streamOf([
        ': ping - 2026-06-05\r\n\r\n',
        'data: {"type":"token","value":"Hello "}\r\n\r\n',
        'data: {"type":"token","value":"world"}\r\n\r\n',
        'data: {"type":"done"}\r\n\r\n',
      ]),
    );

    expect(events).toEqual([
      { type: 'token', value: 'Hello ' },
      { type: 'token', value: 'world' },
      { type: 'done' },
    ]);
  });

  it('reassembles a CRLF separator split across chunks', async () => {
    const events = await collect(
      streamOf([
        'data: {"type":"token","value":"hi"}\r\n\r',
        '\ndata: {"type":"done"}\r\n\r\n',
      ]),
    );

    expect(events).toEqual([
      { type: 'token', value: 'hi' },
      { type: 'done' },
    ]);
  });

  it('ignores interleaved comment/ping lines and event/id fields', async () => {
    const events = await collect(
      streamOf([
        ': ping\n\n',
        'event: token\nid: 1\ndata: {"type":"token","value":"hi"}\n\n',
        ': ping\n\n',
        'data: {"type":"done"}\n\n',
      ]),
    );

    expect(events).toEqual([
      { type: 'token', value: 'hi' },
      { type: 'done' },
    ]);
  });
});
