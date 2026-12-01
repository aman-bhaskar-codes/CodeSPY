import type { EvidenceMarker } from "../../source/evidenceMarkers";
import type { AgentViewModel } from "../state/viewModel";
import { sourceRanges, verdictOf } from "./ClaimChip";

/** One marker for each source place a claim cites, for the editor's gutter. */
export function markersOf(view: AgentViewModel | undefined): EvidenceMarker[] {
  const out: EvidenceMarker[] = [];
  for (const claim of Object.values(view?.claims ?? {}))
    for (const range of sourceRanges(claim))
      out.push({
        claimId: claim.claim_id,
        path: range.path,
        line: range.start_line,
        verdict: verdictOf(claim),
        text: claim.text,
      });
  return out;
}
