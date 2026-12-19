# New Project

CodeSPY's New Project command creates a named repository, uploads a README-only starter through the existing ZIP intake, waits for admission and opens a session on the admitted snapshot. The scaffold uses Markdown because the current upload policy excludes HTML. An approved agent edit can create HTML inside the execution sandbox. An explicit Build prompt selects Improve and uses the usual approval policy.

## Local verification

One connected Chrome test passed through the New Project command, real API and admission worker, disposable PostgreSQL, durable agent loop and Docker workspace. The test confirmed that the newly opened session differed from the original, that its only initial file was README.md, and that the user could approve the app creation and a separate command. The command ran a Python smoke test in Docker and printed its pass marker. Chrome then loaded the resulting HTML bytes and verified that submitting the form added a visible task.

The model responses were scripted. The fixture used an in-memory admission queue and a fixture source reader that verified the admitted file digest. The browser checked the HTML directly. This run covers the add-task behavior. Autonomous model performance, filtering, persistence and hosted preview are outside its evidence.

The local router scored 20/20 development and 18/20 held-out with zero incorrect Improve routes. The intake and ZIP suites passed 15 tests and frontend type checking passed.

## Live Gemini verification

On 18 December 2026, the owner confirmed billing was disabled for the configured key. A fresh README-only project was created through the Chrome workbench and real admission worker. Gemini 3.6 Flash used the Improve workflow, inspected the starter and proposed the complete index.html. The patch was approved and applied in the disposable Docker workspace. No scripted model responses were used.

A separate Google Chrome context with service workers and external requests blocked loaded the exact HTML saved from that workspace. The assertions added two tasks, completed one, confirmed that Open hid the completed task, reloaded the page, checked both saved completion states and reapplied the Open filter. All passed.

The combined Playwright test timed out waiting for the requested sandbox smoke-test marker. Gemini ran preliminary environment checks and requested an additional approval. Its own smoke test and final report were not verified. The Chrome behavior result came from the independent browser run. The disposable stack was removed.

## Smoke test rerun

The live Chrome regression passed in 2.5 minutes with Gemini 3.6 Flash. The prompt supplied one Python command and the test checked the exact command before approving it. The same run verified the marker in tool output and a zero exit code, then checked task creation, completion, filtering and reload persistence in an isolated Chrome context. The disposable stack was removed.
