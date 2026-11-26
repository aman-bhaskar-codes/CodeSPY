import type { AgentEvent } from "../protocol";
import type { EventSourceFactory } from "../state/sseClient";
import type { FakeAgent } from "./fakeAgent";

/** The SSE frame the server writes for an event (`id:` omitted for transient events). */
export function toSseFrame(event: AgentEvent): string {
  const id = event.seq ? `id: ${event.seq}\n` : "";
  return `${id}event: ${event.type}\ndata: ${JSON.stringify(event)}\n\n`;
}

type Handler = (event: Event) => void;

/**
 * An `EventSource` stand-in connected to a `FakeAgent`: it replays events after the `after` the URL
 * names, then follows new ones. `agent.disconnectAll()` fires `onerror` as a dropped connection does.
 */
export function fakeEventSourceFor(agent: FakeAgent): EventSourceFactory {
  class FakeEventSource {
    onopen: ((event: Event) => void) | null = null;
    onerror: ((event: Event) => void) | null = null;
    onmessage: ((event: MessageEvent) => void) | null = null;
    readyState = 0;
    private readonly handlers = new Map<string, Handler[]>();
    private unsubscribe: (() => void) | null = null;
    private unregister: (() => void) | null = null;

    constructor(readonly url: string) {
      const after = Number(
        new URL(url, "http://fake.invalid").searchParams.get("after") ?? 0,
      );
      this.unregister = agent.registerConnection(url, () => this.fail());
      queueMicrotask(() => {
        if (this.readyState === 2) return;
        this.readyState = 1;
        this.onopen?.(new Event("open"));
        for (const event of agent.eventsAfter(after)) this.dispatch(event);
        this.unsubscribe = agent.subscribe((event) => this.dispatch(event));
      });
    }

    addEventListener(type: string, handler: Handler): void {
      this.handlers.set(type, [...(this.handlers.get(type) ?? []), handler]);
    }

    removeEventListener(type: string, handler: Handler): void {
      this.handlers.set(
        type,
        (this.handlers.get(type) ?? []).filter((h) => h !== handler),
      );
    }

    close(): void {
      this.readyState = 2;
      this.unsubscribe?.();
      this.unregister?.();
    }

    private fail(): void {
      if (this.readyState === 2) return;
      this.close();
      this.onerror?.(new Event("error"));
    }

    private dispatch(event: AgentEvent): void {
      const message = new MessageEvent(event.type, {
        data: JSON.stringify(event),
      });
      for (const handler of this.handlers.get(event.type) ?? [])
        handler(message);
    }
  }
  return FakeEventSource as unknown as EventSourceFactory;
}
