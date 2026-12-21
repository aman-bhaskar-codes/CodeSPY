import type {
  ContextChip,
  DiffFile,
  EvidenceClaim,
  EvidenceRef,
  PlanStep,
  OfferedTool,
  WorkflowRouted,
  SessionLimits,
  StreamReset,
  TestFailure,
  ToolCallCompleted,
  ToolCallProposed,
  Usage,
  WorkspaceConflict,
} from "../protocol";

export type SessionStatus =
  | "idle"
  | "running"
  | "waiting_approval"
  | "interrupted"
  | "completed"
  | "failed"
  | "cancelled";
export type SessionMode = "plan" | "act";

export interface MessageView {
  id: string;
  role: "user" | "assistant";
  text: string;
  completed: boolean;
  turn: number;
  context: ContextChip[];
  stopReason?: string;
  usage?: Usage | null;
  claimIds: string[];
  thinking: string[];
}

export type ToolStatus = "proposed" | "running" | ToolCallCompleted["status"];

export interface ToolView {
  id: string;
  tool: string;
  toolClass: ToolCallProposed["class"] | "unknown";
  risk?: ToolCallProposed["risk"];
  source?: OfferedTool["source"];
  argsPreview: string;
  status: ToolStatus;
  summary: string;
  stdout: string;
  stderr: string;
  truncated: boolean;
  redactions: number;
  bytes: number;
  evidence: EvidenceRef[];
  /** How many pictures of the run the server kept (fetched on demand). */
  frameCount: number;
  turn: number;
}

export interface ApprovalView {
  id: string;
  kind: "tool_call" | "patch" | "plan" | "publish";
  ref: string;
  reason: string;
  ruleMatched: string | null;
  expiresAt: string;
  status: "pending" | "approved" | "rejected" | "expired";
  scope?: "once" | "session_rule";
  rule?: string | null;
  turn: number;
}

export interface DiffView {
  patchId: string;
  baseRevision: number;
  files: DiffFile[];
  decision?: "applied" | "rejected" | "partially_applied";
  hunksApplied: string[];
  turn: number;
}

export interface PlanView {
  id: string;
  steps: PlanStep[];
  requiresApproval: boolean;
  decision?: "approved" | "rejected" | "edited";
  turn: number;
}

export interface TestView {
  toolCallId: string;
  runner: string;
  passed: number;
  failed: number;
  skipped: number;
  failures: TestFailure[];
  turn: number;
}

export interface ErrorView {
  seq: number;
  code: string;
  message: string;
  retryable: boolean;
  scope: "turn" | "session";
  turn: number;
}

export interface CheckpointView {
  id: string;
  label: string;
  revision: number;
  turn: number;
  restored?: "files" | "conversation" | "both";
}

export interface RevisionView {
  revision: number;
  author: "agent" | "user";
  changedPaths: string[];
  checkpointId: string | null;
  /** When the server recorded it (ms since the epoch), if the event said. */
  at?: number;
}

export interface TerminalView {
  id: string;
  owner: "agent" | "user";
  open: boolean;
  exitCode: number | null;
}

export type TimelineKind =
  | "message"
  | "workflow"
  | "tool"
  | "approval"
  | "diff"
  | "plan"
  | "test"
  | "error"
  | "checkpoint"
  | "conflict";

/** One row of the conversation, in the order its first event arrived. `id` indexes the matching map. */
export interface TimelineItem {
  kind: TimelineKind;
  id: string;
  seq: number;
  turn: number;
}

export interface AgentViewModel {
  sessionId: string;
  /** The highest sequence number applied; events at or below it are ignored. */
  lastSeq: number;
  status: SessionStatus;
  mode: SessionMode;
  turn: number;
  limits: SessionLimits | null;
  messages: Record<string, MessageView>;
  workflows: Record<number, WorkflowRouted>;
  tools: Record<string, ToolView>;
  approvals: Record<string, ApprovalView>;
  diffs: Record<string, DiffView>;
  plans: Record<string, PlanView>;
  tests: Record<string, TestView>;
  claims: Record<string, EvidenceClaim>;
  checkpoints: Record<string, CheckpointView>;
  terminals: Record<string, TerminalView>;
  revisions: RevisionView[];
  conflicts: WorkspaceConflict[];
  errors: ErrorView[];
  timeline: TimelineItem[];
  /** Set by a `stream.reset`: the stream was cut off and the client must load what it missed. */
  resync: StreamReset["reason"] | null;
}

export function emptyView(sessionId: string): AgentViewModel {
  return {
    sessionId,
    lastSeq: 0,
    status: "idle",
    mode: "plan",
    turn: 0,
    limits: null,
    messages: {},
    workflows: {},
    tools: {},
    approvals: {},
    diffs: {},
    plans: {},
    tests: {},
    claims: {},
    checkpoints: {},
    terminals: {},
    revisions: [],
    conflicts: [],
    errors: [],
    timeline: [],
    resync: null,
  };
}
