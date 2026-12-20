---
name: add-fullstack-feature
description: Add a feature that spans the data, the API and the screen, one verified slice at a time.
verify:
  - run the repository's own test command with run_tests
---

Work in thin vertical slices, never layer by layer.

1. Read first. Find how a similar feature is built: where its data model, route or handler, and screen live, and how it is tested. Follow that pattern; do not introduce a new framework or style.
2. State the slice in one sentence (what a person can do afterwards), then list the files you expect to touch: data, API, screen, test. If the list is larger than about six files, split the feature and do the first slice only.
3. Build the data and API part first. Add or change one test that fails for the right reason, make it pass, and run the repository's tests.
4. Build the screen part next, reusing existing components and the existing way of calling the API. Handle the empty, loading and error states, not only the success state.
5. Run the tests again. If the repository can start a preview, start it and check the new behaviour once end to end; say what you checked.
6. Finish with what changed (files and why), what you ran and its result, and what you did not do. If anything could not be run, say so plainly instead of calling the work done.

Do not edit unrelated files, rename things for style, or add dependencies without asking. Never put secrets in code or tests.
