import type { AgentViewModel } from "../state/viewModel";
import { ClaimChip, verdictOf } from "./ClaimChip";
import styles from "./AgentPanel.module.css";

const KINDS = [
  { kind: "observation", title: "Observations" },
  { kind: "derivation", title: "Derivations" },
  { kind: "inference", title: "Inferences" },
  { kind: "unknown", title: "Unknowns" },
] as const;

/** Every claim the session made, grouped by kind. Unknowns are listed, never dropped; contradicted claims come first. */
export function EvidenceView({ view }: { view: AgentViewModel | undefined }) {
  const claims = Object.values(view?.claims ?? {});
  if (claims.length === 0)
    return <p className={styles.muted}>The agent has made no claims yet.</p>;
  const rank = (c: (typeof claims)[number]) =>
    verdictOf(c) === "contradicted" ? 0 : verdictOf(c) === "unverified" ? 1 : 2;
  return (
    <div>
      {KINDS.map(({ kind, title }) => {
        const group = claims
          .filter((c) => c.kind === kind)
          .sort((a, b) => rank(a) - rank(b));
        if (group.length === 0) return null;
        return (
          <section
            key={kind}
            aria-label={title}
            className={styles.evidenceGroup}
          >
            <h3>
              {title} ({group.length})
            </h3>
            <ul className={styles.claims}>
              {group.map((claim) => (
                <ClaimChip key={claim.claim_id} claim={claim} />
              ))}
            </ul>
          </section>
        );
      })}
    </div>
  );
}
