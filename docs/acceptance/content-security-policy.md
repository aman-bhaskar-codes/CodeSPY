# Acceptance: the production build under a strict Content-Security-Policy

## What exists

| Part                                                                                      | Where                                          |
| ----------------------------------------------------------------------------------------- | ---------------------------------------------- |
| A browser test that builds the app, serves it, adds the policy below to every page and fails on any violation | `frontend/tests/csp/csp.spec.ts`, `playwright.csp.config.ts`, `npm run test:e2e:csp` |
| Monaco's theme colours are turned into the long hex form it accepts                       | `frontend/src/features/editor/monacoSetup.ts` (`toHex`) |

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
