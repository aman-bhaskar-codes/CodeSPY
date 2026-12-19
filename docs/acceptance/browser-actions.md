# Interactive preview actions

The Preview check workflow can offer `run_session_browser_actions` in Act mode when the user names one preview port. Every batch requires an approval. Actions use exact accessible names and roles, with up to twelve operations and a bounded overall deadline. Stop cancels an active browser batch and removes its disposable container.

The worker copies the bounded HTML response from the selected session preview into a fresh sandboxed Chromium browser. Only that HTML is served inside the container. Docker runs with no network, no host mounts, a read-only root, and all capabilities dropped. Browser routing and content security policy block external requests. The namespace profile is based on the [Moby seccomp defaults](https://github.com/moby/profiles/blob/main/seccomp/default.json), with the namespace calls described in [Playwright's Docker guide](https://playwright.dev/docs/docker) and the chroot call used by Chromium's namespace sandbox. The existing script-disabled observer remains available separately.

Evidence includes the source HTML digest, completed actions, Chromium policy block and page-error counts, and redacted visible text. Interactive runs support self-contained HTML and inline JavaScript. They do not broker subresources or preserve browser storage across separate batches. Screenshot capture is not implemented.

Build the local image with `bash scripts/build_preview_actions_image.sh`. Enable it in a dev-container worker with local workflow routing, `AGENT_BROWSER_ACTIONS_IMAGE=codespy-preview-actions:local`, and `AGENT_BROWSER_ACTIONS_SECCOMP` set to the absolute path to `docker/preview-actions/seccomp.json`.

## Local verification

A connected Chrome run drove the agent UI against disposable PostgreSQL and Docker. In isolated Chromium, the agent filled and clicked controls to add two tasks, completed one, selected the Open filter, reloaded, and asserted that the open task remained visible. The response included the visible text and a blocked-request count. The fixture attempted an external fetch. The test inspected the live isolation settings, pressed Stop during another batch, and checked that the browser container disappeared and the session was interrupted. The local model fixture exercised the agent interface without provider calls.

Seven browser action validation tests, thirteen existing static preview tests, and frontend type checking passed.
