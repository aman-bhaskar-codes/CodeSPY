import { ApiError, mutationHeaders, request } from "../../api/client";

export interface ApprovalAnswer {
  decision: "approved" | "rejected";
  scope?: "once" | "session_rule";
  rule?: string;
}

export interface PatchAnswer {
  decision: "apply" | "reject";
  /** The hunks to apply; omitted means all of them. */
  hunks?: string[];
}

/** What the panel can ask of a session. The real implementation talks to the API; tests pass fakes. */
export interface AgentCommands {
  sendMessage: (sessionId: string, text: string) => Promise<void>;
  answerApproval: (
    sessionId: string,
    approvalId: string,
    answer: ApprovalAnswer,
  ) => Promise<void>;
  decidePatch: (
    sessionId: string,
    patchId: string,
    answer: PatchAnswer,
  ) => Promise<void>;
  interrupt: (sessionId: string) => Promise<void>;
}

const path = (sessionId: string) => `/agent-sessions/${sessionId}`;

const SESSION_ID =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export interface StartedSession {
  id: string;
}

/** Opens an agent session on a snapshot. The key makes a repeated click return the same session. */
export function startAgentSession(
  csrf: string,
  repositoryId: string,
  snapshotId: string,
  mode: "plan" | "act" = "act",
  key: string = crypto.randomUUID(),
): Promise<StartedSession> {
  return request<StartedSession>("/agent-sessions", {
    method: "POST",
    headers: mutationHeaders(csrf, key),
    body: JSON.stringify({
      repository_id: repositoryId,
      snapshot_id: snapshotId,
      mode,
    }),
  }).then((session) => {
    // The id goes into the address, so it must be what a session id looks like.
    if (typeof session?.id !== "string" || !SESSION_ID.test(session.id))
      throw new ApiError(502, "invalid_response");
    return session;
  });
}

export function createAgentCommands(csrf: string): AgentCommands {
  const post = (url: string, body?: unknown, key?: string) =>
    request<unknown>(url, {
      method: "POST",
      headers: mutationHeaders(csrf, key),
      body: body === undefined ? undefined : JSON.stringify(body),
    }).then(() => undefined);
  return {
    sendMessage: (sessionId, text) =>
      post(`${path(sessionId)}/messages`, { text, context: [] }),
    answerApproval: (sessionId, approvalId, answer) =>
      post(
        `${path(sessionId)}/approvals/${encodeURIComponent(approvalId)}`,
        answer,
      ),
    decidePatch: (sessionId, patchId, answer) =>
      post(`${path(sessionId)}/patches/${encodeURIComponent(patchId)}`, answer),
    interrupt: (sessionId) => post(`${path(sessionId)}/interrupt`),
  };
}
