# Extension gallery probe (EX-0, research brief "VS Code extensions")

Question: does the VS Code server in this build install an extension from a gallery that is not Microsoft's?

**Answer: yes, with two requirements the CodeSPY gallery proxy must meet.** Run on 2026-12-10 against the source-built server
(Code - OSS 1.145.2, arm64) with a stub gallery (`scripts/extension_gallery_probe.py`) and the CLI install path.

## How to repeat
1. `python3 scripts/extension_gallery_probe.py` (serves on :8765 and writes `work/gallery-probe/`).
2. Copy `work/reh-built-dir/product.json` with `extensionsGallery` set (`serviceUrl`, `itemUrl`, `resourceUrlTemplate`,
   `extensionUrlTemplate`, `controlUrl`) to the stub's address.
3. In a dev container: `code-server-oss --server-data-dir /tmp/sd --install-extension codespy.hello-probe`.

## What was learned
| Finding | Detail |
|---|---|
| The server honours a custom `extensionsGallery` in its own `product.json` | It POSTed the standard `extensionquery` and downloaded from the answer |
| Asset links must come from `versions[].assetUri` (and `fallbackAssetUri`) | The `files[].source` form is ignored: the server asked for `undefined/Microsoft.VisualStudio.Code.Manifest`. Assets are fetched as `<assetUri>/<assetType>`, with `?redirect=true&install=true` on the package |
| `controlUrl` should be answered | A missing one made the server try `127.0.0.1:80` (harmless, but noisy and a failed request) |
| Signature verification fails with `NotSigned` | The server verifies extension signatures by default and only Microsoft's marketplace signs. Installing succeeded with `extensions.verifySignature: false` in **User** settings (`<server-data>/data/User/settings.json`); the Machine settings file was not read by the CLI |
| Installed and listed | `codespy.hello-probe@1.0.0` appeared in `--list-extensions --show-versions` |

## Consequences for the design
- The proxy must emit `assetUri`/`fallbackAssetUri`, answer `controlUrl`, and set the signature setting off for the server;
  CodeSPY's own SHA-256 pinning and curated list replace Microsoft's signatures (plan item 2 and 5).
- Not yet checked: installing through the workbench UI (the workbench's `extensionsGallery` is still `undefined`),
  the web-worker extension host under the page's Content-Security-Policy, Open VSX's own response format, and which
  GitHub extensions exist on Open VSX.

## Proxy test (2026-12-10): a real install through CodeSPY's gallery
`backend/app/services/extensions/gallery.py` and `backend/app/api/gallery_routes.py` (curated tier, off unless
`CODESPY_GALLERY_ENABLED=1`; `CODESPY_GALLERY_KEY` opens the server's address). Run against real Open VSX:

- `code-server-oss --install-extension esbenp.prettier-vscode` in a dev container, with `extensionsGallery` pointing at
  `/api/v1/extensions/gallery-key/<key>`: **installed `esbenp.prettier-vscode@12.4.0`**; the package was fetched once and kept by hash.
- `evil.thing` (not on the curated list): refused, never fetched.
- What the client needs beyond the probe: a `files` list per version (the client builds its asset list from it, then fetches the
  manifest first); the `Microsoft.VisualStudio.Code.Engine` property (without it the extension is called incompatible with
  the server); Open VSX downloads redirect to `openvsx.eclipsecontent.org`, which the adapter follows and nothing else.
- Server address: the server cannot send a cookie or header, so its address carries a secret key; the browser address needs a sign-in.

Still open: pointing the server's `product.json` and the workbench's `extensionsGallery` at the proxy through the gateway (done by hand
here), the web extension host under the page's Content-Security-Policy, installing from the Extensions view, the nightly smoke suite
and version pins.

## Workbench test (2026-12-10): search and install from the Extensions view
`GALLERY=1 REMOTE=1 scripts/vscode_connected_tests.sh extensions.spec.ts` passes: the Extensions view searches CodeSPY's gallery on the
page's own origin, finds **Prettier**, and **Trust Publisher & Install** puts `esbenp.prettier-vscode@12.4.0` into the dev container's
server. The page made no request to another origin (the test fails on any).

What it took, beyond the CLI install:
- `product.ts`: `extensionsGallery` on the page origin, behind `VITE_CODESPY_GALLERY=1` (the API only answers when its gallery is on).
- `services.ts`: the gallery override was `webOnly`, which hides the dev container's server from the install logic; it is web-only
  only without a dev environment. The gallery manifest says `allPublicRepositorySigned: false`, or the Install button stays disabled
  ("not signed"): CodeSPY's list and package check replace Microsoft's signatures.
- The workbench's search is a POST with no anti-forgery header, and the server's has no cookie: both search paths skip that header
  check (`is_gallery_query`); the browser address still needs the sign-in, the server's address needs the key.
- The server, not the browser, downloads the package, using `assetUri` and then `fallbackAssetUri`. `CODESPY_GALLERY_FALLBACK_BASE`
  is the address the container can reach; the harness serves it on its own port (8011, `keyed_gallery_app`) because the main app
  answers only its own host name and sits behind the sign-in.
- Readmes drew badges from `img.shields.io` and `github.com`. The gallery now strips images and embeds from readmes and changelogs.

Still open: the web extension host under the page's Content-Security-Policy (web extensions such as icon themes), version pins and the
smoke suite, how the hosted container reaches the fallback address under the no-network default, and a CSP `img-src` as a second layer.

## Pins (2026-12-10)
`scripts/pin_curated_extensions.py` fetches each curated extension from the registry, runs the gallery's package checks and writes the
version and the package SHA-256 into `curated.json`. All six entries are pinned (Prettier 12.4.0, ESLint 3.0.34, Ruff 2026.98.0, YAML
2.1.2026121008, Even Better TOML 0.21.2, vscode-icons 13.0.0). A second download of each through the gallery matched its hash, and a
version other than the pin is refused. A pin means "this exact package was fetched and passed the checks", not "this extension was
tested running here": the nightly smoke suite (install, activate, one feature each) is still to be built. Review the diff of
`curated.json` whenever it is re-pinned.
