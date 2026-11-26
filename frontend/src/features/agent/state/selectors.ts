import type {
  ApprovalView,
  AgentViewModel,
  MessageView,
  TimelineItem,
  ToolView,
} from "./viewModel";

/** Approvals still waiting for the person, oldest first. */
export function selectPendingApprovals(view: AgentViewModel): ApprovalView[] {
  return view.timeline
    .filter((item) => item.kind === "approval")
    .map((item) => view.approvals[item.id])
    .filter(
      (a): a is ApprovalView => a !== undefined && a.status === "pending",
    );
}

/** The tool that is executing now, if any. */
export function selectRunningTool(view: AgentViewModel): ToolView | undefined {
  return Object.values(view.tools).find((tool) => tool.status === "running");
}

/** Timeline rows of one turn, in order. */
export function selectTurn(view: AgentViewModel, turn: number): TimelineItem[] {
  return view.timeline.filter((item) => item.turn === turn);
}

/** The assistant message being written, if any. */
export function selectStreamingMessage(
  view: AgentViewModel,
): MessageView | undefined {
  return Object.values(view.messages).find(
    (m) => m.role === "assistant" && !m.completed,
  );
}

/** Claims whose provenance points into a file, for editor gutter markers. */
export function selectClaimsForFile(view: AgentViewModel, path: string) {
  return Object.values(view.claims).filter((claim) =>
    (claim.provenance ?? []).some((p) => "path" in p && p.path === path),
  );
}

/** Whether the person can still change the session's course (it is not over). */
export function selectIsActive(view: AgentViewModel): boolean {
  return !["completed", "failed", "cancelled"].includes(view.status);
}

/** Whether the composer should queue rather than send: the agent is working or waiting. */
export function selectIsBusy(view: AgentViewModel): boolean {
  return view.status === "running" || view.status === "waiting_approval";
}
