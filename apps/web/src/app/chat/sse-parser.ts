import type { ServerSentEvent } from '@robochat/shared-types';

/**
 * A blank-line event boundary in any SSE line ending. A partial `\r\n\r` at a
 * chunk boundary intentionally does not match, so a CRLF split across reads is
 * buffered until the next chunk completes it.
 */
const EVENT_SEPARATOR = /\r\n\r\n|\n\n|\r\r/;

/**
 * Parse an SSE response body into typed `ServerSentEvent`s.
 *
 * Pure and independently testable: UTF-8 decodes the byte stream, buffers
 * across chunks, splits events on blank lines, accumulates `data:` lines, and
 * ignores comment lines (`:` keep-alive pings from sse-starlette) and the
 * `event:`/`id:` fields. Each event's data payload is JSON-parsed and yielded
 * typed.
 */
export async function* parseSse(
  body: ReadableStream<Uint8Array>,
): AsyncGenerator<ServerSentEvent> {
  const reader = body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';

  try {
    while (true) {
      const { done, value } = await reader.read();
      if (value) {
        buffer += decoder.decode(value, { stream: true });
      }

      // Events are separated by a blank line. The separator may use any SSE
      // line ending — sse-starlette defaults to CRLF, so events arrive
      // delimited by `\r\n\r\n`. Process every complete event in the buffer,
      // leaving any partial trailing event (including a CRLF split across
      // chunks) for the next read.
      let match: RegExpExecArray | null;
      while ((match = EVENT_SEPARATOR.exec(buffer)) !== null) {
        const rawEvent = buffer.slice(0, match.index);
        buffer = buffer.slice(match.index + match[0].length);
        const event = toEvent(rawEvent);
        if (event !== undefined) {
          yield event;
        }
      }

      if (done) {
        break;
      }
    }
  } finally {
    reader.releaseLock();
  }
}

/**
 * Turn one raw SSE event block into a typed event, or `undefined` when it
 * carries no data (e.g. a lone comment/ping).
 */
function toEvent(rawEvent: string): ServerSentEvent | undefined {
  const dataLines: string[] = [];
  for (const line of rawEvent.split(/\r\n|\r|\n/)) {
    // Comment lines (including sse-starlette `: ping`) start with `:`.
    if (line.startsWith(':')) {
      continue;
    }
    if (line.startsWith('data:')) {
      // A single leading space after the colon is part of the framing.
      dataLines.push(line.slice(5).replace(/^ /, ''));
    }
    // `event:`/`id:`/`retry:` fields are intentionally ignored.
  }

  if (dataLines.length === 0) {
    return undefined;
  }
  return JSON.parse(dataLines.join('\n')) as ServerSentEvent;
}
