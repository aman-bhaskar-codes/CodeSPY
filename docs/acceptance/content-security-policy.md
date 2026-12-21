# Acceptance: the production build under a strict Content-Security-Policy

## What exists

| Part                                                                                                          | Where                                                                                |
| ------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------ |
| A browser test that builds the app, serves it, adds the policy below to every page and fails on any violation | `frontend/tests/csp/csp.spec.ts`, `playwright.csp.config.ts`, `npm run test:e2e:csp` |
| Monaco's theme colours are turned into the long hex form it accepts                                           | `frontend/src/features/editor/monacoSetup.ts` (`toHex`)                              |

## The policy to send from the web server

```
default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:;
font-src 'self' data:; connect-src 'self'; worker-src 'self' blob:; object-src 'none';
base-uri 'none'; form-action 'self'; frame-ancestors 'none'
```

`'unsafe-inline'` is needed for styles only: Monaco and xterm set inline styles. Scripts are never inline.
`connect-src 'self'` covers the API and the terminal WebSocket when they share the page's origin
(behind one domain); a separate API origin has to be added.

## Checks

1. The shell, Go to file, Monaco (workers, fonts, styles) and the search panel run in the production build with no `securitypolicyviolation` event and no console message about the policy.
2. The test found a real bug: in the production build the CSS minifier writes `#cccccc` as `#ccc`, Monaco rejects a short colour in its theme, and the editor silently fell back to plain numbered lines. Colours are now normalised, and the test asserts that Monaco actually starts.

## Limits

- The terminal (xterm.js) is not part of this run, since it needs an agent session; it uses the same inline styles and a same-origin WebSocket.
- The test sets the header itself; nothing in this repository serves the built frontend, so the owner's web server or CDN has to send it.
- `frame-ancestors` only works as a header, which is the case here.

## The workbench build

The VS Code workbench (`/vscode.html`, the default entry) runs under the same policy except for `blob:` images:

```
default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; font-src 'self' data:;
connect-src 'self'; worker-src 'self' blob:; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'
```

`frontend/tests/vscode/connected/workbench-csp.spec.ts` builds the workbench, serves it behind the local API, adds this policy to the page and
fails on any violation while the workbench loads, the Agent panel opens, quick open runs and the terminal panel is toggled. Run it with
`PRODUCTION=1 scripts/vscode_connected_tests.sh tests/vscode/connected/workbench-csp.spec.ts`. Removing `blob:` from `worker-src` makes it fail
(the editor's workers), so the test does bite. `backend/tests/unit/test_host_csp.py` keeps the Caddyfile's two policies equal to the tested ones.

Not covered: extension webviews, extension wasm, the preview iframe and a live terminal session. If any of them needs `frame-src` or
`'wasm-unsafe-eval'`, add it with a test that shows the need.

## Which entry opens

`/` now opens the workbench for a new visitor; `?shell=classic` opens the classic shell and is remembered in the browser (`?shell=vscode`
switches back). The classic specs set that preference in their Playwright config.
