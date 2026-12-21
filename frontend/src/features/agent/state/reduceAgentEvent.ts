import {
  isKnownAgentEvent,
  type AgentEvent,
  type KnownAgentEvent,
} from "../protocol";
import {
  emptyView,
  type AgentViewModel,
  type MessageView,
  type TimelineKind,
  type ToolView,
} from "./viewModel";

/**
 * Offsets in the protocol count UTF-16 code units, which is what JavaScript strings are made of,
 * so `text.length` is the number of units already held.
 */
function appendAt(current: string, offset: number, text: string): string {
  const have = current.length;
  if (offset > have) return current; // a gap: the completed message or a refetch carries the rest
  return current + text.slice(have - offset);
}

function withTimeline(
  view: AgentViewModel,
  kind: TimelineKind,
  id: string,
  seq: number,
  turn: number,
): AgentViewModel["timeline"] {
  if (view.timeline.some((item) => item.kind === kind && item.id === id))
    return view.timeline;
  return [...view.timeline, { kind, id, seq, turn }];
}

function userOrAssistant(
  view: AgentViewModel,
  id: string,
  role: MessageView["role"],
  turn: number,
): MessageView {
  return (
    view.messages[id] ?? {
      id,
      role,
      text: "",
      completed: false,
      turn,
      context: [],
      claimIds: [],
      thinking: [],
    }
  );
}

function blankTool(id: string, turn: number): ToolView {
  return {
    id,
    tool: "unknown",
    toolClass: "unknown",
    argsPreview: "",
    status: "proposed",
    summary: "",
    stdout: "",
    stderr: "",
    truncated: false,
    redactions: 0,
    frameCount: 0,
    bytes: 0,
    evidence: [],
    turn,
  };
}

function apply(view: AgentViewModel, event: KnownAgentEvent): AgentViewModel {
  const { seq, turn } = event;
  switch (event.type) {
    case "session.created":
      return {
        ...view,
        mode: event.payload.mode,
        status: "idle",
      };
    case "session.status":
      return { ...view, status: event.payload.status };
    case "session.mode.changed":
      return { ...view, mode: event.payload.mode };
    case "session.limits":
      return { ...view, limits: event.payload };
    case "message.user": {
      const p = event.payload;
      const message: MessageView = {
        ...userOrAssistant(view, p.message_id, "user", turn),
        role: "user",
        text: p.text,
        completed: true,
        context: p.context ?? [],
      };
      return {
        ...view,
        messages: { ...view.messages, [p.message_id]: message },
        timeline: withTimeline(view, "message", p.message_id, seq, turn),
      };
    }
    case "message.started": {
      const id = event.payload.message_id;
      return {
        ...view,
        messages: {
          ...view.messages,
          [id]: userOrAssistant(view, id, "assistant", turn),
        },
        timeline: withTimeline(view, "message", id, seq, turn),
      };
    }
    case "message.delta": {
      const { message_id: id, offset, text } = event.payload;
      const message = userOrAssistant(view, id, "assistant", turn);
      if (message.completed) return view; // the completed text is authoritative
      const next = appendAt(message.text, offset, text);
      return {
        ...view,
        messages: { ...view.messages, [id]: { ...message, text: next } },
        timeline: withTimeline(view, "message", id, seq, turn),
      };
    }
    case "message.completed": {
      const p = event.payload;
      const message: MessageView = {
        ...userOrAssistant(view, p.message_id, "assistant", turn),
        text: p.text,
        completed: true,
        stopReason: p.stop_reason,
        usage: p.usage ?? null,
        claimIds: (p.claims ?? []).map((c) => c.claim_id),
      };
      return {
        ...view,
        messages: { ...view.messages, [p.message_id]: message },
        timeline: withTimeline(view, "message", p.message_id, seq, turn),
      };
    }
    case "thinking.summary": {
      const { message_id: id, text } = event.payload;
      const message = userOrAssistant(view, id, "assistant", turn);
      return {
        ...view,
        messages: {
          ...view.messages,
          [id]: { ...message, thinking: [...message.thinking, text] },
        },
        timeline: withTimeline(view, "message", id, seq, turn),
      };
    }
    case "workflow.routed":
      return {
        ...view,
        workflows: { ...view.workflows, [turn]: event.payload },
        timeline: withTimeline(view, "workflow", String(turn), seq, turn),
      };
    case "tool.call.proposed": {
      const p = event.payload;
      if (view.tools[p.tool_call_id]) return view;
      const tool: ToolView = {
        ...blankTool(p.tool_call_id, turn),
        tool: p.tool,
        toolClass: p.class,
        source: view.workflows[turn]?.tools.find((tool) => tool.id === p.tool)
          ?.source,
        risk: p.risk,
        argsPreview: p.args_preview ?? "",
      };
      return {
        ...view,
        tools: { ...view.tools, [p.tool_call_id]: tool },
        timeline: withTimeline(view, "tool", p.tool_call_id, seq, turn),
      };
    }
    case "tool.call.started": {
      const id = event.payload.tool_call_id;
      const tool = view.tools[id];
      if (!tool || tool.status !== "proposed") return view;
      return {
        ...view,
        tools: { ...view.tools, [id]: { ...tool, status: "running" } },
      };
    }
    case "tool.call.output": {
      const { tool_call_id: id, stream, offset, text } = event.payload;
      const tool = view.tools[id] ?? blankTool(id, turn);
      const next = appendAt(tool[stream], offset, text);
      if (next === tool[stream] && view.tools[id]) return view;
      return {
        ...view,
        tools: { ...view.tools, [id]: { ...tool, [stream]: next } },
        timeline: withTimeline(view, "tool", id, seq, turn),
      };
    }
    case "tool.call.completed": {
      const p = event.payload;
      const tool =
        view.tools[p.tool_call_id] ?? blankTool(p.tool_call_id, turn);
      return {
        ...view,
        tools: {
          ...view.tools,
          [p.tool_call_id]: {
            ...tool,
            status: p.status,
            summary: p.summary ?? "",
            truncated: p.truncated ?? false,
            redactions: p.redactions ?? 0,
            bytes: p.bytes ?? 0,
            evidence: p.evidence ?? [],
            frameCount: p.frame_count ?? 0,
          },
        },
        timeline: withTimeline(view, "tool", p.tool_call_id, seq, turn),
      };
    }
    case "approval.requested": {
      const p = event.payload;
      return {
        ...view,
        approvals: {
          ...view.approvals,
          [p.approval_id]: {
            id: p.approval_id,
            kind: p.subject.kind,
            ref: p.subject.ref,
            reason: p.reason ?? "",
            ruleMatched: p.rule_matched ?? null,
            expiresAt: p.expires_at,
            status: "pending",
            turn,
          },
        },
        timeline: withTimeline(view, "approval", p.approval_id, seq, turn),
      };
    }
    case "approval.resolved": {
      const p = event.payload;
      const approval = view.approvals[p.approval_id];
      if (!approval) return view;
      return {
        ...view,
        approvals: {
          ...view.approvals,
          [p.approval_id]: {
            ...approval,
            status: p.decision,
            scope: p.scope,
            rule: p.rule ?? null,
          },
        },
      };
    }
    case "diff.proposed": {
      const p = event.payload;
      return {
        ...view,
        diffs: {
          ...view.diffs,
          [p.patch_id]: {
            patchId: p.patch_id,
            baseRevision: p.base_revision,
            files: p.files,
            hunksApplied: [],
            turn,
          },
        },
        timeline: withTimeline(view, "diff", p.patch_id, seq, turn),
      };
    }
    case "diff.decided": {
      const p = event.payload;
      const diff = view.diffs[p.patch_id];
      if (!diff) return view;
      return {
        ...view,
        diffs: {
          ...view.diffs,
          [p.patch_id]: {
            ...diff,
            decision: p.decision,
            hunksApplied: p.hunks_applied ?? [],
          },
        },
      };
    }
    case "plan.proposed": {
      const p = event.payload;
      return {
        ...view,
        plans: {
          ...view.plans,
          [p.plan_id]: {
            id: p.plan_id,
            steps: p.steps,
            requiresApproval: p.requires_approval ?? false,
            turn,
          },
        },
        timeline: withTimeline(view, "plan", p.plan_id, seq, turn),
      };
    }
    case "plan.updated": {
      const p = event.payload;
      const plan = view.plans[p.plan_id];
      if (!plan) return view;
      return {
        ...view,
        plans: { ...view.plans, [p.plan_id]: { ...plan, steps: p.steps } },
      };
    }
    case "plan.decided": {
      const p = event.payload;
      const plan = view.plans[p.plan_id];
      if (!plan) return view;
      return {
        ...view,
        plans: {
          ...view.plans,
          [p.plan_id]: { ...plan, decision: p.decision },
        },
      };
    }
    case "test.result": {
      const p = event.payload;
      return {
        ...view,
        tests: {
          ...view.tests,
          [p.tool_call_id]: {
            toolCallId: p.tool_call_id,
            runner: p.runner,
            passed: p.passed,
            failed: p.failed,
            skipped: p.skipped,
            failures: p.failures ?? [],
            turn,
          },
        },
        timeline: withTimeline(view, "test", p.tool_call_id, seq, turn),
      };
    }
    case "evidence.claim": {
      const p = event.payload;
      return { ...view, claims: { ...view.claims, [p.claim_id]: p } };
    }
    case "checkpoint.created": {
      const p = event.payload;
      return {
        ...view,
        checkpoints: {
          ...view.checkpoints,
          [p.checkpoint_id]: {
            id: p.checkpoint_id,
            label: p.label ?? "",
            revision: p.revision,
            turn: p.turn,
          },
        },
        timeline: withTimeline(view, "checkpoint", p.checkpoint_id, seq, turn),
      };
    }
    case "checkpoint.restored": {
      const p = event.payload;
      const checkpoint = view.checkpoints[p.checkpoint_id];
      if (!checkpoint) return view;
      return {
        ...view,
        checkpoints: {
          ...view.checkpoints,
          [p.checkpoint_id]: { ...checkpoint, restored: p.restore },
        },
      };
    }
    case "workspace.revision": {
      const p = event.payload;
      if (view.revisions.some((r) => r.revision === p.revision)) return view;
      return {
        ...view,
        revisions: [
          ...view.revisions,
          {
            revision: p.revision,
            author: p.author,
            changedPaths: p.changed_paths ?? [],
            checkpointId: p.checkpoint_id ?? null,
            at: Number.isFinite(Date.parse(event.ts))
              ? Date.parse(event.ts)
              : undefined,
          },
        ],
      };
    }
    case "workspace.conflict":
      return {
        ...view,
        conflicts: [...view.conflicts, event.payload],
        timeline: withTimeline(view, "conflict", `conflict:${seq}`, seq, turn),
      };
    case "terminal.opened": {
      const p = event.payload;
      return {
        ...view,
        terminals: {
          ...view.terminals,
          [p.terminal_id]: {
            id: p.terminal_id,
            owner: p.owner,
            open: true,
            exitCode: null,
          },
        },
      };
    }
    case "terminal.closed": {
      const p = event.payload;
      const terminal = view.terminals[p.terminal_id] ?? {
        id: p.terminal_id,
        owner: p.owner,
        open: true,
        exitCode: null,
      };
      return {
        ...view,
        terminals: {
          ...view.terminals,
          [p.terminal_id]: {
            ...terminal,
            open: false,
            exitCode: p.exit_code ?? null,
          },
        },
      };
    }
    case "error": {
      const p = event.payload;
      return {
        ...view,
        errors: [
          ...view.errors,
          {
            seq,
            code: p.code,
            message: p.message,
            retryable: p.retryable ?? false,
            scope: p.scope ?? "turn",
            turn,
          },
        ],
        timeline: withTimeline(view, "error", `error:${seq}`, seq, turn),
      };
    }
    case "stream.reset":
      return { ...view, resync: event.payload.reason };
  }
}

/**
 * Folds one event into the view. Pure and idempotent: an event at or below `lastSeq` changes nothing,
 * a delta applies only where it continues the text already held, and an unknown event type only
 * advances the sequence. A transient event (sequence 0) never advances it.
 */
export function reduceAgentEvent(
  view: AgentViewModel,
  event: AgentEvent,
): AgentViewModel {
  if (event.seq !== 0 && event.seq <= view.lastSeq) return view;
  const base =
    event.seq === 0
      ? view
      : { ...view, lastSeq: event.seq, turn: Math.max(view.turn, event.turn) };
  if (!isKnownAgentEvent(event)) return base;
  return apply(base, event);
}

/** The view after folding events in order, starting from nothing. */
export function foldEvents(
  sessionId: string,
  events: readonly AgentEvent[],
): AgentViewModel {
  return events.reduce(reduceAgentEvent, emptyView(sessionId));
}

/** Loading what a reset skipped clears the flag; the next event proves the stream is whole. */
export function clearResync(view: AgentViewModel): AgentViewModel {
  return view.resync === null ? view : { ...view, resync: null };
}
