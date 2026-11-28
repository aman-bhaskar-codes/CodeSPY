import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { ClaimChip } from "./ClaimChip";
import { EvidenceView } from "./EvidenceView";
import { OpenSourceContext } from "./openSource";
import { emptyView } from "../state/viewModel";
import type { EvidenceClaim } from "../protocol";

afterEach(cleanup);

const claim = (patch: Partial<EvidenceClaim>): EvidenceClaim => ({
  claim_id: "c",
  kind: "observation",
  text: "a claim",
  ...patch,
});

it("says the verdict in words, and never calls an unchecked or contradicted claim verified", () => {
  render(
    <ul>
      <ClaimChip claim={claim({ claim_id: "1" })} />
      <ClaimChip claim={claim({ claim_id: "2", verifier: "contradicted" })} />
      <ClaimChip claim={claim({ claim_id: "3", verifier: "verified" })} />
    </ul>,
  );
  const items = screen.getAllByRole("listitem");
  expect(items[0]).toHaveTextContent("unverified");
  expect(items[1]).toHaveTextContent("contradicted");
  expect(items[1]).not.toHaveTextContent(/(?<!un)verified/);
  expect(items[2]).toHaveTextContent("verified");
});

it("offers to open the cited source when it can, and shows it as text when it cannot", () => {
  const source = {
    provenance: [
      {
        kind: "source_range",
        path: "app/auth.py",
        start_line: 58,
        end_line: 60,
      },
    ],
  } as Partial<EvidenceClaim>;
  const { unmount } = render(
    <ul>
      <ClaimChip claim={claim(source)} />
    </ul>,
  );
  expect(screen.queryByRole("button")).not.toBeInTheDocument();
  expect(screen.getByText("app/auth.py:58")).toBeInTheDocument();
  unmount();
  const open = vi.fn();
  render(
    <OpenSourceContext value={open}>
      <ul>
        <ClaimChip claim={claim(source)} />
      </ul>
    </OpenSourceContext>,
  );
  fireEvent.click(screen.getByRole("button", { name: "Open app/auth.py:58" }));
  expect(open).toHaveBeenCalledWith("app/auth.py", 58);
});

it("groups claims by kind, keeps unknowns visible and lists contradicted ones first", () => {
  const view = {
    ...emptyView("s"),
    claims: {
      a: claim({
        claim_id: "a",
        kind: "observation",
        text: "ok one",
        verifier: "verified",
      }),
      b: claim({
        claim_id: "b",
        kind: "observation",
        text: "bad one",
        verifier: "contradicted",
      }),
      u: claim({ claim_id: "u", kind: "unknown", text: "cannot tell" }),
    },
  };
  render(<EvidenceView view={view} />);
  const observations = screen.getByRole("region", { name: "Observations" });
  const rows = observations.querySelectorAll("li");
  expect(rows[0]).toHaveTextContent("bad one");
  expect(screen.getByRole("region", { name: "Unknowns" })).toHaveTextContent(
    "cannot tell",
  );
  expect(
    screen.queryByRole("region", { name: "Inferences" }),
  ).not.toBeInTheDocument();
});

it("says so when there are no claims", () => {
  render(<EvidenceView view={undefined} />);
  expect(screen.getByText(/no claims yet/)).toBeInTheDocument();
});
