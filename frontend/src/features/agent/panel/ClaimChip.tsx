import { CircleCheck, CircleHelp, CircleX, TriangleAlert } from "lucide-react";
import { StatusBadge } from "../../../ui/StatusBadge";
import type { EvidenceClaim } from "../protocol";
import { useOpenSource } from "./openSource";
import styles from "./AgentPanel.module.css";

type Verifier = NonNullable<EvidenceClaim["verifier"]>;

/** Words and an icon for each verdict, so colour is never the only signal. */
const VERDICT: Record<
  Verifier,
  {
    word: string;
    tone: "success" | "warning" | "danger";
    icon: typeof CircleCheck;
  }
> = {
  verified: { word: "verified", tone: "success", icon: CircleCheck },
  unverified: { word: "unverified", tone: "warning", icon: CircleHelp },
  contradicted: { word: "contradicted", tone: "danger", icon: CircleX },
};

export function verdictOf(claim: EvidenceClaim): Verifier {
  return claim.verifier ?? "unverified";
}

export function provenanceText(provenance: readonly object[]): string {
  return provenance
    .map((p) => {
      const v = p as Record<string, unknown>;
      if (typeof v.path === "string")
        return `${v.path}:${String(v.start_line)}-${String(v.end_line)}`;
      if (typeof v.tool_call_id === "string")
        return `result of ${v.tool_call_id}`;
      if (typeof v.statement_id === "string")
        return `report ${String(v.statement_id)}`;
      return "binary range";
    })
    .join("; ");
}

/** The source-file places a claim cites. */
export function sourceRanges(
  claim: EvidenceClaim,
): { path: string; start_line: number }[] {
  const out: { path: string; start_line: number }[] = [];
  for (const p of claim.provenance ?? [])
    if ("path" in p && "start_line" in p)
      out.push({ path: p.path, start_line: p.start_line });
  return out;
}

/** One claim: its kind, the verifier's verdict (word and icon), its text, and where it comes from. */
export function ClaimChip({ claim }: { claim: EvidenceClaim }) {
  const open = useOpenSource();
  const verdict = VERDICT[verdictOf(claim)];
  const Icon = verdict.icon;
  const sources = sourceRanges(claim);
  return (
    <li
      className={styles.claim}
      data-verdict={verdictOf(claim)}
      title={provenanceText(claim.provenance ?? [])}
    >
      <StatusBadge>
        {claim.kind === "unknown" && (
          <TriangleAlert size={12} aria-hidden="true" />
        )}{" "}
        {claim.kind}
      </StatusBadge>{" "}
      <StatusBadge tone={verdict.tone}>
        <Icon size={12} aria-hidden="true" /> {verdict.word}
      </StatusBadge>{" "}
      <span>{claim.text}</span>
      {sources.map((source) => {
        const label = `${source.path}:${source.start_line}`;
        return open ? (
          <button
            key={label}
            type="button"
            className={styles.claimSource}
            aria-label={`Open ${label}`}
            onClick={() => open(source.path, source.start_line)}
          >
            {label}
          </button>
        ) : (
          <code key={label} className={styles.muted}>
            {" "}
            {label}
          </code>
        );
      })}
    </li>
  );
}
