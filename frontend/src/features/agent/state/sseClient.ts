import {
  AGENT_EVENT_TYPES,
  parseAgentEvent,
  type AgentEvent,
} from "../protocol";

export type EventSourceFactory = new (
  url: string,
  init?: EventSourceInit,
) => EventSource;

export interface StreamCallbacks {
  onEvent: (event: AgentEvent) => void;
  /** The connection broke; `retryInMs` says when the next attempt starts. */
  onDisconnect?: (retryInMs: number) => void;
  onConnect?: () => void;
  /** An event this client cannot read (an unsupported version or a malformed envelope). */
  onUnreadable?: (error: unknown) => void;
}

export interface StreamOptions extends StreamCallbacks {
  url: (after: number) => string;
  /** The sequence to resume after; updated as events arrive. */
  after: () => number;
  eventSource?: EventSourceFactory;
  /** Backoff in milliseconds for attempt n (0-based). */
  backoff?: (attempt: number) => number;
  setTimer?: (fn: () => void, ms: number) => unknown;
  clearTimer?: (handle: unknown) => void;
}

export interface StreamHandle {
  close: () => void;
}

const defaultBackoff = (attempt: number) => Math.min(250 * 2 ** attempt, 8000);

/**
 * One SSE connection that resumes after the last sequence it saw, whether the browser or this code
 * reconnects. The browser's own retry would resend `Last-Event-ID`; here the connection is closed and
 * reopened with `after=`, so the resume point is always the store's, not the transport's.
 */
export function openAgentStream(options: StreamOptions): StreamHandle {
  const Source = options.eventSource ?? EventSource;
  const backoff = options.backoff ?? defaultBackoff;
  const setTimer =
    options.setTimer ?? ((fn: () => void, ms: number) => setTimeout(fn, ms));
  const clearTimer =
    options.clearTimer ??
    ((h: unknown) => clearTimeout(h as ReturnType<typeof setTimeout>));
  let source: EventSource | null = null;
  let timer: unknown = null;
  let attempt = 0;
  let closed = false;

  const connect = () => {
    if (closed) return;
    source = new Source(options.url(options.after()), {
      withCredentials: true,
    });
    source.onopen = () => {
      attempt = 0;
      options.onConnect?.();
    };
    // The server names every frame (`event: <type>`), so a listener is needed per type; a type this
    // client does not know is never delivered, which is how unknown events are ignored.
    const deliver = (message: Event) => {
      let event: AgentEvent;
      try {
        event = parseAgentEvent(
          JSON.parse((message as MessageEvent<string>).data),
        );
      } catch (error) {
        options.onUnreadable?.(error);
        return;
      }
      options.onEvent(event);
    };
    for (const type of AGENT_EVENT_TYPES)
      source.addEventListener(type, deliver);
    source.onerror = () => {
      source?.close();
      source = null;
      if (closed) return;
      const wait = backoff(attempt++);
      options.onDisconnect?.(wait);
      timer = setTimer(connect, wait);
    };
  };
  connect();

  return {
    close() {
      closed = true;
      if (timer !== null) clearTimer(timer);
      source?.close();
      source = null;
    },
  };
}
