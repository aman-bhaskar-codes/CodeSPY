import type { AgentEvent } from "../protocol";

/** An event before it has a sequence number or a time: what a scenario writes. */
export interface EventDraft {
  type: string;
  turn: number;
  payload: Record<string, unknown>;
  parent?: string;
}

export interface FakeAgentOptions {
  /** The session id for events a scenario enqueues (recorded scripts carry their own). */
  sessionId?: string;
  /** Hold the script at each approval until `resolveApproval` is called, as the real loop does. */
  gateApprovals?: boolean;
}

type Listener = (event: AgentEvent) => void;

/**
 * A scripted stand-in for the server side of one session. It owns an event log that grows as the script
 * is played, serves the pages the real `/events` route serves, and pushes new events to subscribers.
 * Delivery is explicit (`step`, `run`) so a test decides when each event lands.
 */
export class FakeAgent {
  readonly delivered: AgentEvent[] = [];
  private readonly events: AgentEvent[];
  readonly connections: string[] = [];
  private position = 0;
  private gate: string | null = null;
  private pendingGate: string | null = null;
  private readonly listeners = new Set<Listener>();
  private readonly drops = new Set<() => void>();

  constructor(
    script: readonly AgentEvent[] = [],
    private readonly options: FakeAgentOptions = {},
  ) {
    this.events = [...script];
  }

  get script(): readonly AgentEvent[] {
    return this.events;
  }

  get sessionId(): string {
    return this.options.sessionId ?? this.events[0]?.session_id ?? "";
  }

  /** Adds events to the end of the script, numbered after those already in it. */
  enqueue(drafts: readonly EventDraft[]): void {
    for (const draft of drafts) {
      const seq = this.events.length + 1;
      this.events.push({
        v: 1,
        session_id: this.sessionId,
        seq,
        type: draft.type,
        ts: new Date(
          Date.UTC(2026, 10, 25, 10, 0, 0) + seq * 250,
        ).toISOString(),
        turn: draft.turn,
        ...(draft.parent ? { parent: draft.parent } : {}),
        payload: draft.payload,
      } as AgentEvent);
    }
  }

  /** Drops events that have not been delivered yet, as stopping a turn does. */
  discardPending(): void {
    this.events.length = this.position;
  }

  /** How many scripted events have not gone out yet. */
  get pending(): number {
    return this.events.length - this.position;
  }

  get finished(): boolean {
    return this.position >= this.events.length;
  }

  /** The approval the script is waiting on, if any. */
  get waitingFor(): string | null {
    return this.gate;
  }

  subscribe(listener: Listener): () => void {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  }

  /** Stored events after a sequence, as the `/events` route returns them. */
  eventsAfter(after: number, limit = 500): AgentEvent[] {
    return this.delivered.filter((e) => e.seq > after).slice(0, limit);
  }

  /** Delivers the next scripted event, or nothing when the script is over or held at an approval. */
  step(): AgentEvent | null {
    if (this.gate !== null || this.finished) return null;
    const event = this.events[this.position++]!;
    this.delivered.push(event);
    if (this.options.gateApprovals) this.holdAtApproval(event);
    for (const listener of [...this.listeners]) listener(event);
    return event;
  }

  /**
   * The server writes the approval and the status change that follows it together, so the hold begins
   * after that status event, when the script has one, and at the approval itself when it does not.
   */
  private holdAtApproval(event: AgentEvent): void {
    if (event.type === "approval.requested") {
      this.pendingGate = (event.payload as { approval_id: string }).approval_id;
    }
    if (this.pendingGate === null) return;
    const upcoming = this.events[this.position];
    const statusFollows =
      event.type === "approval.requested" &&
      upcoming?.type === "session.status";
    if (!statusFollows) {
      this.gate = this.pendingGate;
      this.pendingGate = null;
    }
  }

  /** Delivers events until the script ends, is held, or `count` events have gone out. */
  run(count = Infinity): number {
    let delivered = 0;
    while (delivered < count && this.step()) delivered += 1;
    return delivered;
  }

  /** Releases the script held at an approval. The decision itself is already in the script. */
  resolveApproval(approvalId: string): boolean {
    if (this.gate !== approvalId) return false;
    this.gate = null;
    return true;
  }

  /** Cuts every open stream, as a network drop would. */
  disconnectAll(): void {
    for (const drop of [...this.drops]) drop();
  }

  /** Tells every open stream the client is too far behind, then ends them, as the server does. */
  reset(reason: "replay_limit" | "backpressure" | "schema_upgrade"): void {
    const event: AgentEvent = {
      v: 1,
      session_id: this.sessionId,
      seq: 0,
      type: "stream.reset",
      ts: new Date(0).toISOString(),
      turn: 0,
      payload: { reason },
    };
    for (const listener of [...this.listeners]) listener(event);
  }

  /** Used by the fake transport to register an open connection. */
  registerConnection(url: string, drop: () => void): () => void {
    this.connections.push(url);
    this.drops.add(drop);
    return () => this.drops.delete(drop);
  }
}
