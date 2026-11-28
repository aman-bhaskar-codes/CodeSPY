/** Small pieces the coding scenario's plan mode and session list share with the fixture server. */

export interface PlanStepDraft {
  id: string;
  title: string;
  status: "pending";
}

/** The three steps the scripted plan proposes. */
export const PLAN_STEPS: readonly PlanStepDraft[] = [
  {
    id: "s1",
    title: "Change the expiry check in auth.py to include the boundary",
    status: "pending",
  },
  {
    id: "s2",
    title: "Fix the lifetime calculation in tokens.py",
    status: "pending",
  },
  {
    id: "s3",
    title: "Run the test suite and report the result",
    status: "pending",
  },
];

export const PLAN_TEXT =
  "Here is my plan. I will not change anything until you approve it:\n\n" +
  PLAN_STEPS.map((s, i) => `${i + 1}. ${s.title}`).join("\n");

/** The list title of a session: its first user message cut to 60 characters, or a placeholder. */
export function sessionTitle(firstMessage: string | null): string {
  const text = (firstMessage ?? "").trim();
  return text ? text.slice(0, 60) : "New session";
}

/** Deterministic uuid-shaped ids for scripted sessions: c1, c2, ... c9, ca, cb ... (n is 1-based). */
export function scenarioSessionId(n: number): string {
  return `10000000-0000-4000-8000-0000000000${(0xc0 + n).toString(16)}`;
}
