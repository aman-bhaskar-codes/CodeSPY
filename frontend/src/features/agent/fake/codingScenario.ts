import { FakeAgent, type EventDraft } from "./fakeAgent";
import { PLAN_STEPS, PLAN_TEXT, sessionTitle } from "./planScenario";
import { sha256, WorkspaceError, WorkspaceFiles } from "./workspaceFiles";

/** Thrown for a command the session cannot take now; `status` is the HTTP status to answer with. */
export class ScenarioRefusal extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
  ) {
    super(code);
  }
}

export interface ApprovalAnswer {
  decision: "approved" | "rejected";
  scope?: "once" | "session_rule";
  rule?: string | null;
}

export interface PatchAnswer {
  decision: "apply" | "reject";
  hunks?: string[] | null;
}

interface Parked {
  approvalId: string;
  kind: "patch" | "tool_call" | "plan";
  ref: string;
  resume: (answer: ApprovalAnswer & { hunks?: string[] }) => void;
}

const FILES = {
  test: "backend/tests/test_auth.py",
  auth: "backend/app/auth.py",
  tokens: "backend/app/tokens.py",
};

const HUNKS = {
  h1: {
    hunk_id: "h1",
    old_start: 58,
    old_lines: 1,
    new_start: 58,
    new_lines: 1,
    preview: "-    if now > exp:\n+    if now >= exp:",
  },
  h2: {
    hunk_id: "h2",
    old_start: 71,
    old_lines: 1,
    new_start: 71,
    new_lines: 1,
    preview: "-    return age > limit\n+    return age >= limit",
  },
  h3: {
    hunk_id: "h3",
    old_start: 12,
    old_lines: 2,
    new_start: 12,
    new_lines: 2,
    preview:
      "-    ttl = base - 1\n-    return ttl\n+    ttl = base\n+    return ttl",
  },
};

/** What each scripted hunk does to the virtual file it belongs to. */
const HUNK_EDITS: Record<
  string,
  { path: string; search: string; replace: string }
> = {
  h1: { path: FILES.auth, search: "if now > exp:", replace: "if now >= exp:" },
  h2: {
    path: FILES.auth,
    search: "return age > limit",
    replace: "return age >= limit",
  },
  h3: { path: FILES.tokens, search: "ttl = base - 1", replace: "ttl = base" },
};

export type RestoreKind = "files" | "conversation" | "both";

export interface ScenarioOptions {
  mode?: "plan" | "act";
  modelProfile?: string;
}

export interface ScenarioSummary {
  id: string;
  status: string;
  mode: "plan" | "act";
  title: string;
  updated_at: string;
  cost_micros_settled: number;
}

interface Checkpoint {
  id: string;
  revision: number;
}

const utf16 = (text: string) => text.length;

/**
 * The scripted session the first agent panel is built against: the user asks for a fix, the agent reads
 * two files, proposes a three-hunk patch, runs the tests after approval (one fails), proposes a second
 * patch, and reports with evidence. Every event is one the real protocol defines; what a person answers
 * decides which events follow.
 */
export class CodingScenario {
  readonly agent: FakeAgent;
  private status = "idle";
  private turn = 0;
  private parked: Parked | null = null;
  private sessionRule: string | null = null;
  /** The session's virtual files; its revision counter is the scenario's workspace revision. */
  readonly workspace = new WorkspaceFiles();
  private lastConflict: string | null = null;
  private mode: "plan" | "act";
  private cost = 0;
  private firstText: string | null = null;
  private readonly checkpoints: Checkpoint[] = [];
  /** Applied patches in order: the workspace revision they produced and the paths they changed. */
  private readonly applied: { revision: number; paths: string[] }[] = [];
  private counters = {
    message: 0,
    tool: 0,
    approval: 0,
    patch: 0,
    claim: 0,
    plan: 0,
    checkpoint: 0,
  };
  private get revision(): number {
    return this.workspace.revision;
  }
  private set revision(value: number) {
    this.workspace.revision = value;
  }
  private readonly keys = new Map<string, { seq: number; turn: number }>();

  constructor(
    readonly sessionId: string,
    options: ScenarioOptions = {},
  ) {
    this.mode = options.mode ?? "act";
    this.agent = new FakeAgent([], { sessionId });
    this.emit([
      {
        type: "session.created",
        turn: 0,
        payload: {
          mode: this.mode,
          base_snapshot_id: "30000000-0000-4000-8000-000000000001",
          model_profile: options.modelProfile ?? "agent",
          limits: {
            max_steps: 60,
            max_tool_calls: 150,
            cost_micros_limit: 5000000,
          },
        },
      },
    ]);
  }

  // --- commands ---------------------------------------------------------------------------------

  sendMessage(text: string, key: string): { seq: number; turn: number } {
    const earlier = this.keys.get(key);
    if (earlier) return earlier;
    if (this.status !== "idle" && this.status !== "interrupted")
      throw new ScenarioRefusal(409, "invalid_transition");
    this.turn += 1;
    this.firstText ??= text;
    const id = `u${this.turn}`;
    this.emit([
      {
        type: "message.user",
        turn: this.turn,
        payload: { message_id: id, text },
      },
    ]);
    const result = { seq: this.agent.script.length, turn: this.turn };
    this.keys.set(key, result);
    this.setStatus("running");
    if (this.mode === "plan") this.planTurn();
    else this.firstTurn();
    return result;
  }

  resolveApproval(approvalId: string, answer: ApprovalAnswer): void {
    const parked = this.takeParked(approvalId);
    parked.resume(answer);
  }

  decidePatch(patchId: string, answer: PatchAnswer): void {
    if (this.parked?.kind !== "patch" || this.parked.ref !== patchId)
      throw new ScenarioRefusal(409, "invalid_transition");
    const parked = this.takeParked(this.parked.approvalId);
    parked.resume({
      decision: answer.decision === "apply" ? "approved" : "rejected",
      hunks: answer.hunks ?? undefined,
    });
  }

  // --- workspace files (allowed in any status) --------------------------------------------------

  readFile(path: string) {
    return this.workspace.read(path);
  }

  /** A user save: advances the revision and emits `workspace.revision`, or emits one `workspace.conflict`. */
  saveFile(path: string, content: string, baseHash: string | null) {
    try {
      const result = this.workspace.save(path, content, baseHash);
      this.lastConflict = null;
      if (result.changed)
        this.emit([
          {
            type: "workspace.revision",
            turn: this.turn,
            payload: {
              revision: result.revision,
              author: "user",
              changed_paths: [path],
              checkpoint_id: null,
            },
          },
        ]);
      return {
        path: result.path,
        sha256: result.sha256,
        revision: result.revision,
      };
    } catch (error) {
      if (
        error instanceof WorkspaceError &&
        error.code === "workspace_conflict"
      )
        this.noteConflict(error.extra as never);
      throw error;
    }
  }

  /** Test hook: the agent changes a file now; the revision event goes out on the normal timer. */
  agentEdit(path: string, content: string) {
    const result = this.workspace.agentWrite(path, content);
    this.lastConflict = null;
    this.emit([
      {
        type: "workspace.revision",
        turn: this.turn,
        payload: {
          revision: result.revision,
          author: "agent",
          changed_paths: [path],
          checkpoint_id: null,
        },
      },
    ]);
    return result;
  }

  private noteConflict(info: {
    path: string;
    expected_hash: string | null;
    actual_hash: string | null;
    author_of_actual: "agent" | "user";
  }) {
    // The event schema wants two hashes; an absent file counts as empty content.
    const empty = sha256("");
    const payload = {
      path: info.path,
      expected_hash: info.expected_hash ?? empty,
      actual_hash: info.actual_hash ?? empty,
      author_of_actual: info.author_of_actual,
    };
    const key = JSON.stringify(payload);
    if (key === this.lastConflict) return;
    this.lastConflict = key;
    this.emit([{ type: "workspace.conflict", turn: this.turn, payload }]);
  }

  /** Switches between plan and act; only when nothing is running. */
  setMode(mode: "plan" | "act"): void {
    if (this.status !== "idle" && this.status !== "interrupted")
      throw new ScenarioRefusal(409, "invalid_transition");
    this.mode = mode;
    this.emit([
      {
        type: "session.mode.changed",
        turn: this.turn,
        payload: { mode, by: "user" },
      },
    ]);
  }

  /**
   * Restores a checkpoint. "files" and "both" emit a user-authored `workspace.revision` listing the
   * files changed after the checkpoint and forget those patches. The rest of the script's state is
   * deliberately cosmetic: the revision counter keeps rising (revisions never repeat), and the next
   * message replays the same script from its start whatever was restored, so "conversation" changes
   * nothing but the event it emits.
   */
  restoreCheckpoint(checkpointId: string, restore: RestoreKind): void {
    const checkpoint = this.checkpoints.find((c) => c.id === checkpointId);
    if (!checkpoint) throw new ScenarioRefusal(404, "checkpoint_not_found");
    if (this.status !== "idle" && this.status !== "interrupted")
      throw new ScenarioRefusal(409, "invalid_transition");
    this.emit([
      {
        type: "checkpoint.restored",
        turn: this.turn,
        payload: { checkpoint_id: checkpointId, restore },
      },
    ]);
    if (restore === "conversation") return;
    const after = this.applied.filter((a) => a.revision > checkpoint.revision);
    this.applied.splice(this.applied.length - after.length, after.length);
    this.revision += 1;
    this.emit([
      {
        type: "workspace.revision",
        turn: this.turn,
        payload: {
          revision: this.revision,
          author: "user",
          changed_paths: [...new Set(after.flatMap((a) => a.paths))],
          checkpoint_id: null,
        },
      },
    ]);
  }

  /** The row the session list shows, from the scenario's current state. */
  summary(): ScenarioSummary {
    const last = this.agent.script.at(-1);
    return {
      id: this.sessionId,
      status: this.status,
      mode: this.mode,
      title: sessionTitle(this.firstText),
      updated_at:
        last?.ts ?? new Date(Date.UTC(2026, 10, 25, 10)).toISOString(),
      cost_micros_settled: this.cost,
    };
  }

  interrupt(): void {
    if (this.status === "idle")
      throw new ScenarioRefusal(409, "invalid_transition");
    this.agent.discardPending();
    this.parked = null;
    this.emit([
      {
        type: "session.status",
        turn: this.turn,
        payload: { status: "interrupted", reason: "interrupted by the user" },
      },
    ]);
    this.status = "interrupted";
  }

  cancel(): void {
    this.agent.discardPending();
    this.parked = null;
    this.setStatus("cancelled");
  }

  // --- the script -------------------------------------------------------------------------------

  /** Plan mode: read, then propose a plan and wait. No patch, no command. */
  private planTurn() {
    const t = this.turn;
    this.assistant(t, "I'll read the failing test and the code it covers.");
    this.tool(t, "read_file", "read", FILES.test, "low", "42 lines");
    this.tool(t, "read_file", "read", FILES.auth, "low", "120 lines");
    this.assistant(t, PLAN_TEXT);
    this.counters.plan += 1;
    const planId = `p${this.counters.plan}`;
    this.emit([
      {
        type: "plan.proposed",
        turn: t,
        payload: {
          plan_id: planId,
          steps: PLAN_STEPS.map((s) => ({ ...s })),
          requires_approval: true,
        },
      },
    ]);
    this.park(t, "plan", planId, "the plan needs approval", (answer) => {
      const approved = answer.decision === "approved";
      this.emit([
        {
          type: "plan.decided",
          turn: t,
          payload: {
            plan_id: planId,
            decision: approved ? "approved" : "rejected",
            by: "user",
          },
        },
      ]);
      if (approved) {
        this.mode = "act";
        this.emit([
          {
            type: "session.mode.changed",
            turn: t,
            payload: { mode: "act", by: "user" },
          },
        ]);
        this.assistant(t, "Plan approved. Switching to act mode.");
      } else {
        this.assistant(t, "Understood. I will not proceed.");
      }
      this.finish(t);
    });
  }

  private firstTurn() {
    const t = this.turn;
    this.assistant(t, "I'll read the failing test and the code it covers.");
    this.tool(t, "read_file", "read", FILES.test, "low", "42 lines");
    this.tool(t, "read_file", "read", FILES.auth, "low", "120 lines");
    this.assistant(
      t,
      "The expiry check uses `>` where it must use `>=`. I'll change it in **three places**:\n\n- `auth.py`: the expiry check and the age check\n- `tokens.py`: the lifetime calculation",
    );
    this.proposePatch(
      t,
      [
        { path: FILES.auth, hunks: [HUNKS.h1, HUNKS.h2] },
        { path: FILES.tokens, hunks: [HUNKS.h3] },
      ],
      (applied) => this.afterFirstPatch(applied),
    );
  }

  private afterFirstPatch(applied: string[]) {
    const t = this.turn;
    if (applied.length === 0) {
      this.assistant(t, "Understood. I changed nothing.");
      this.finish(t);
      return;
    }
    this.assistant(
      t,
      `Applied ${applied.length} of 3 hunks. Running the tests now.`,
    );
    this.runTests(
      t,
      () => {
        this.assistant(
          t,
          "One test still fails: the lifetime calculation in `tokens.py` is off by one. I'll fix that last hunk.",
        );
        this.proposePatch(
          t,
          [{ path: FILES.tokens, hunks: [HUNKS.h3] }],
          (second) => this.afterSecondPatch(second),
        );
      },
      false,
    );
  }

  private afterSecondPatch(applied: string[]) {
    const t = this.turn;
    if (applied.length === 0) {
      this.assistant(t, "Understood. The remaining test still fails.");
      this.finish(t);
      return;
    }
    this.runTests(t, () => this.report(t), true);
  }

  private report(t: number) {
    const claims = [
      this.claim(t, "All 12 tests pass after the change.", [
        { kind: "tool_result", tool_call_id: `tc${this.counters.tool}` },
      ]),
      this.claim(
        t,
        "The comparison that expired tokens too early is in backend/app/auth.py, lines 58 to 60.",
        [
          {
            kind: "source_range",
            path: FILES.auth,
            start_line: 58,
            end_line: 60,
          },
        ],
      ),
    ];
    this.assistant(
      t,
      "Fixed. The expiry and lifetime checks now include the boundary, and **all 12 tests pass**.",
      claims,
    );
    this.finish(t);
  }

  private finish(t: number) {
    this.cost = 42000;
    this.emit([
      {
        type: "session.limits",
        turn: t,
        payload: {
          steps_used: 5,
          steps_max: 60,
          tool_calls_used: this.counters.tool,
          tool_calls_max: 150,
          tokens_in: 9200,
          tokens_out: 410,
          cost_micros_reserved: 0,
          cost_micros_settled: 42000,
          cost_micros_limit: 5000000,
        },
      },
    ]);
    this.setStatus("idle");
  }

  // --- building blocks --------------------------------------------------------------------------

  private runTests(t: number, then: () => void, passes: boolean) {
    const id = this.nextTool();
    const failing = !passes;
    this.emit([
      {
        type: "tool.call.proposed",
        turn: t,
        payload: {
          tool_call_id: id,
          tool: "run_tests",
          class: "exec",
          args_preview: "npm test",
          risk: "medium",
        },
      },
    ]);
    const execute = () => {
      const lines = failing
        ? [
            "> npm test\n",
            "PASS  test_login\n",
            "FAIL  test_token_expiry\n",
            "  expected 3600, received 3599\n",
            "Tests: 1 failed, 11 passed\n",
          ]
        : [
            "> npm test\n",
            "PASS  test_login\n",
            "PASS  test_token_expiry\n",
            "Tests: 12 passed\n",
          ];
      const out: EventDraft[] = [
        { type: "tool.call.started", turn: t, payload: { tool_call_id: id } },
      ];
      let offset = 0;
      for (const text of lines) {
        out.push({
          type: "tool.call.output",
          turn: t,
          payload: { tool_call_id: id, stream: "stdout", offset, text },
        });
        offset += utf16(text);
      }
      out.push({
        type: "tool.call.completed",
        turn: t,
        payload: {
          tool_call_id: id,
          status: "ok",
          summary: failing ? "1 failed, 11 passed" : "12 passed",
          bytes: offset,
        },
      });
      out.push({
        type: "test.result",
        turn: t,
        payload: failing
          ? {
              tool_call_id: id,
              runner: "npm",
              passed: 11,
              failed: 1,
              skipped: 0,
              failures: [
                {
                  name: "test_token_expiry",
                  file: FILES.test,
                  line: 31,
                  message: "expected 3600, received 3599",
                },
              ],
            }
          : {
              tool_call_id: id,
              runner: "npm",
              passed: 12,
              failed: 0,
              skipped: 0,
              failures: [],
            },
      });
      this.emit(out);
      then();
    };
    if (this.sessionRule) {
      execute(); // a rule the person chose earlier covers this command
      return;
    }
    this.park(t, "tool_call", id, "commands need approval", (answer) => {
      const approved = answer.decision === "approved";
      if (!approved) {
        this.emit([
          {
            type: "tool.call.completed",
            turn: t,
            payload: {
              tool_call_id: id,
              status: "denied",
              summary: "denied by the user",
            },
          },
        ]);
        this.assistant(t, "Understood. I did not run the tests.");
        this.finish(t);
        return;
      }
      if (answer.scope === "session_rule")
        this.sessionRule = answer.rule ?? "run_tests *";
      execute();
    });
  }

  private proposePatch(
    t: number,
    files: { path: string; hunks: (typeof HUNKS)[keyof typeof HUNKS][] }[],
    next: (applied: string[]) => void,
  ) {
    const call = this.nextTool();
    this.counters.patch += 1;
    const patchId = `patch${this.counters.patch}`;
    const all = files.flatMap((f) => f.hunks.map((h) => h.hunk_id));
    this.emit([
      {
        type: "tool.call.proposed",
        turn: t,
        payload: {
          tool_call_id: call,
          tool: "apply_patch",
          class: "edit",
          args_preview: files.map((f) => f.path).join(", "),
          risk: "medium",
        },
      },
      {
        type: "diff.proposed",
        turn: t,
        payload: {
          patch_id: patchId,
          base_revision: this.revision,
          files: files.map((f) => ({
            path: f.path,
            change: "modify",
            hunks: f.hunks,
          })),
        },
      },
    ]);
    this.park(t, "patch", patchId, "edits need approval", (answer) => {
      const applied =
        answer.decision === "approved"
          ? (answer.hunks ?? all).filter((h) => all.includes(h))
          : [];
      if (applied.length > 0)
        this.emit([
          {
            type: "tool.call.started",
            turn: t,
            payload: { tool_call_id: call },
          },
        ]);
      this.decide(t, patchId, applied, all.length, files);
      this.emit([
        {
          type: "tool.call.completed",
          turn: t,
          payload:
            applied.length > 0
              ? {
                  tool_call_id: call,
                  status: "ok",
                  summary: `applied ${applied.length} of ${all.length} hunks`,
                }
              : {
                  tool_call_id: call,
                  status: "denied",
                  summary: "rejected by the user",
                },
        },
      ]);
      next(applied);
    });
  }

  private decide(
    t: number,
    patchId: string,
    applied: string[],
    total: number,
    files: { path: string; hunks: { hunk_id: string }[] }[],
  ) {
    const decision =
      applied.length === 0
        ? "rejected"
        : applied.length === total
          ? "applied"
          : "partially_applied";
    const out: EventDraft[] = [
      {
        type: "diff.decided",
        turn: t,
        payload: {
          patch_id: patchId,
          decision,
          hunks_applied: applied,
          by: "user",
        },
      },
    ];
    if (applied.length > 0) {
      this.revision += 1;
      this.counters.checkpoint += 1;
      const checkpointId = `cp${this.counters.checkpoint}`;
      const paths = files
        .filter((f) => f.hunks.some((h) => applied.includes(h.hunk_id)))
        .map((f) => f.path);
      this.checkpoints.push({ id: checkpointId, revision: this.revision });
      this.applied.push({ revision: this.revision, paths });
      for (const id of applied) {
        const edit = HUNK_EDITS[id];
        if (edit)
          this.workspace.agentReplace(edit.path, edit.search, edit.replace);
      }
      this.lastConflict = null;
      out.push(
        {
          type: "workspace.revision",
          turn: t,
          payload: {
            revision: this.revision,
            author: "agent",
            changed_paths: paths,
            checkpoint_id: checkpointId,
          },
        },
        {
          type: "checkpoint.created",
          turn: t,
          payload: {
            checkpoint_id: checkpointId,
            label: `After applying ${applied.length} hunk(s)`,
            revision: this.revision,
            turn: t,
          },
        },
      );
    }
    this.emit(out);
  }

  private park(
    t: number,
    kind: "patch" | "tool_call" | "plan",
    ref: string,
    reason: string,
    resume: Parked["resume"],
  ) {
    this.counters.approval += 1;
    const approvalId = `a${this.counters.approval}`;
    this.emit([
      {
        type: "approval.requested",
        turn: t,
        payload: {
          approval_id: approvalId,
          subject: { kind, ref },
          reason,
          expires_at: new Date(Date.UTC(2026, 10, 25, 10, 30)).toISOString(),
        },
      },
    ]);
    this.setStatus("waiting_approval");
    this.parked = { approvalId, kind, ref, resume };
  }

  private takeParked(approvalId: string): Parked {
    const parked = this.parked;
    if (!parked || parked.approvalId !== approvalId)
      throw new ScenarioRefusal(409, "invalid_transition");
    this.parked = null;
    const resume = parked.resume;
    return {
      ...parked,
      resume: (answer) => {
        this.emit([
          {
            type: "approval.resolved",
            turn: this.turn,
            payload: {
              approval_id: approvalId,
              decision: answer.decision,
              by: "user",
              scope: answer.scope ?? "once",
              ...(answer.scope === "session_rule"
                ? { rule: answer.rule ?? "run_tests *" }
                : {}),
            },
          },
        ]);
        this.setStatus("running");
        resume(answer);
      },
    };
  }

  private assistant(t: number, text: string, claims: string[] = []) {
    this.counters.message += 1;
    const id = `m${this.counters.message}`;
    const out: EventDraft[] = [
      {
        type: "message.started",
        turn: t,
        payload: { message_id: id, model_id: "agent-model" },
      },
    ];
    const parts = text.match(/[\s\S]{1,28}(?:\s|$)/g) ?? [text];
    let offset = 0;
    for (const part of parts) {
      out.push({
        type: "message.delta",
        turn: t,
        payload: { message_id: id, offset, text: part },
      });
      offset += utf16(part);
    }
    out.push({
      type: "message.completed",
      turn: t,
      payload: {
        message_id: id,
        text,
        stop_reason: "end_turn",
        usage: {
          input_tokens: 1200,
          output_tokens: Math.ceil(text.length / 4),
          cache_read_tokens: 0,
          cache_write_tokens: 0,
        },
        claims: claims.map((claim_id) => ({ claim_id })),
      },
    });
    this.emit(out);
  }

  private tool(
    t: number,
    name: string,
    klass: string,
    args: string,
    risk: string,
    summary: string,
  ) {
    const id = this.nextTool();
    this.emit([
      {
        type: "tool.call.proposed",
        turn: t,
        payload: {
          tool_call_id: id,
          tool: name,
          class: klass,
          args_preview: args,
          risk,
        },
      },
      { type: "tool.call.started", turn: t, payload: { tool_call_id: id } },
      {
        type: "tool.call.completed",
        turn: t,
        payload: { tool_call_id: id, status: "ok", summary },
      },
    ]);
  }

  private claim(
    t: number,
    text: string,
    provenance: Record<string, unknown>[],
  ): string {
    this.counters.claim += 1;
    const id = `c${this.counters.claim}`;
    this.emit([
      {
        type: "evidence.claim",
        turn: t,
        payload: {
          claim_id: id,
          kind: "observation",
          text,
          provenance,
          verifier: "verified",
        },
      },
    ]);
    return id;
  }

  private nextTool(): string {
    this.counters.tool += 1;
    return `tc${this.counters.tool}`;
  }

  private setStatus(status: string) {
    if (status === this.status) return;
    this.status = status;
    this.emit([
      { type: "session.status", turn: this.turn, payload: { status } },
    ]);
  }

  private emit(drafts: EventDraft[]) {
    this.agent.enqueue(drafts);
  }
}
