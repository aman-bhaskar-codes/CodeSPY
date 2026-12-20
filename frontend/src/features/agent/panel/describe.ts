/** Plain-language text for what the agent is about to do, so an approval can be judged at a glance. */

const WHAT: Record<string, string> = {
  textbox: "box",
  button: "button",
  combobox: "list",
  checkbox: "checkbox",
  listitem: "item",
  heading: "heading",
};

interface BrowserAction {
  action?: unknown;
  role?: unknown;
  name?: unknown;
  value?: unknown;
}

function step(raw: BrowserAction): string | null {
  const action = typeof raw.action === "string" ? raw.action : "";
  const name = typeof raw.name === "string" ? raw.name : "";
  const value = typeof raw.value === "string" ? raw.value : "";
  const role = typeof raw.role === "string" ? raw.role : "";
  const what = WHAT[role] ?? "element";
  switch (action) {
    case "fill":
      return `Type "${value}" into the ${name} ${what}`;
    case "click":
      return `Click the ${name} ${what}`;
    case "filter":
      return `Choose "${value}" in the ${name} ${what}`;
    case "assert_visible":
      return `Check that the ${name} ${what} is visible`;
    case "assert_hidden":
      return `Check that the ${name} ${what} is hidden`;
    case "reload":
      return "Reload the page";
    case "observe":
      return "Look at the page";
    default:
      return null;
  }
}

export interface ApprovalSummary {
  title: string;
  steps: string[];
}

/** A browser check's `Interactive preview on port N: [...]` preview as a title and one line per step; null for anything else. */
export function summariseBrowserCheck(
  preview: string | undefined,
): ApprovalSummary | null {
  const match = /^Interactive preview on port (\d{1,5}): (\[.*\])$/s.exec(
    preview ?? "",
  );
  if (!match) return null;
  let parsed: unknown;
  try {
    parsed = JSON.parse(match[2]!);
  } catch {
    return null;
  }
  if (!Array.isArray(parsed) || parsed.length === 0) return null;
  const steps = parsed.map((item) =>
    item && typeof item === "object" ? step(item as BrowserAction) : null,
  );
  if (steps.some((line) => line === null)) return null;
  return {
    title: `Check the app in a browser on port ${match[1]}`,
    steps: steps as string[],
  };
}

const RULE_LABELS: Record<string, string> = {
  run_session_browser_actions: "browser checks in the preview",
  start_full_stack_preview: "starting the preview",
  start_static_preview: "starting the preview",
  inspect_preview: "looking at the preview",
};

/** What an "Always allow" rule covers, in words; the rule's own name when it has no friendlier one. */
export function ruleLabel(rule: string): string {
  return RULE_LABELS[rule.replace(/ \*$/, "")] ?? rule;
}
