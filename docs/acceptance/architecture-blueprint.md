# Architecture Blueprint

The Blueprint Markdown export is available under an existing architecture report at `/{report_id}/blueprint`. It uses the report’s immutable snapshot and the admitted source reader. Each displayed citation checks the eligible file identity, exact byte count, SHA-256 digest, and cited line and byte column when a range is present. A mismatched or unavailable citation makes its claim unknown. The export preserves the report’s distinction among observations, derivations, inferences, and unknowns.

A compact Mermaid diagram includes resolved import edges with verified source citations. It uses generated node identifiers, with report labels outside the diagram. Runtime behavior and design intent remain open questions. The verifier checks evidence integrity for deterministic report statements. Semantic entailment for free-form claims, editable Blueprint history, and citation handoff to Improve remain open.

The disposable PostgreSQL holdout published a report, re-read the admitted fixture bytes through a fixture reader, and produced source digests, a cited import range, and a Mermaid diagram. Unit checks passed for altered bytes, a moved or mismatched path, and incorrect coordinates.

The agent message API accepts an optional Blueprint report, section, and zero-based statement index with an explicit Improve request. The server binds the report to the agent session’s repository and snapshot, verifies the statement’s admitted references, and appends locations and digests to the user message. Unknown or unverifiable statements are refused. The Architecture Workbench lets users select a cited statement, supply an instruction, and start a Plan-mode Improve session.

The Blueprint quote verification endpoint checks whether supplied literal text exactly matches its claimed admitted source range. It returns an exact-match flag. The claim endpoint accepts typed text and supports an exact normalized match to a published observation when all its citations verify. It returns unknown for paraphrases, unsupported assertions, and claims that require inference.

The Workbench component test checked the selection and request payload. The disposable PostgreSQL test published a report, verified a supported and an unsupported claim through HTTP, then confirmed that the agent received the selected source citation in its model request. A local capture adapter recorded that request without calling a provider.

## Chrome handoff and approvals

The connected Chrome regression opened the Architecture report from the Workbench, selected a manifest observation and submitted an Improve instruction. The agent session opened in Plan mode. The local model fixture checked that its request contained the verified manifest path and SHA-256 digest and that Plan mode exposed no edit tools. Chrome approved the plan, confirmed the proposed guide was still absent, then applied the separately approved patch and read back the new file from Docker.

The browser used the real admission, report, message, worker, approval and file APIs with disposable PostgreSQL. A local model fixture supplied the plan and edit, so the test made no provider calls.
