import { create } from "zustand";

export type Verdict = "verified" | "unverified" | "contradicted";

/** A claim the agent made about a place in a file, shown in that file's gutter. */
export interface EvidenceMarker {
  claimId: string;
  path: string;
  line: number;
  verdict: Verdict;
  text: string;
}

interface Store {
  markers: readonly EvidenceMarker[];
  set: (markers: readonly EvidenceMarker[]) => void;
}

/** Published by the agent session (when there is one); read by the source editor. */
export const useEvidenceMarkers = create<Store>((set) => ({
  markers: [],
  set: (markers) => set({ markers }),
}));

export const VERDICT_WORD: Record<Verdict, string> = {
  verified: "verified",
  unverified: "unverified",
  contradicted: "contradicted",
};
