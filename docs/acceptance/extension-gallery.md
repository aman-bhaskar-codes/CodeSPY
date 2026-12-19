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

## Package cache verification (2026-12-12)

A pinned package is looked up by its configured SHA-256. The gallery verifies cached bytes against the expected hash
before serving them. A stale version index or mismatched payload triggers a fresh fetch and package validation.
All 17 gallery tests passed, including the changed-pin regression. This run used a test upstream. Live installation
and activation checks for the curated set remain open.

## Prettier formatting and reload

Prettier 12.4.0 passed an end-to-end Chrome test through CodeSPY's Extensions view and
the Code - OSS server in a disposable dev container. The gallery served the real cached VSIX
after verifying its SHA-256 against the curated pin. The test used offline registry metadata
for that package.

The workbench installed Prettier, selected it by name in **Format Document With**, and
saved the expected JavaScript formatting to the mounted workspace. After a workbench reload,
Prettier formatted and saved a second fixture without another installation. This verifies
persistence across a browser reload of the same dev container.

Installed extension icons now load through the authenticated session gateway. The gateway
uses the host's unversioned resource handler so a source-built host and the workbench can
have different product quality labels. The connected test verified a 200 for Prettier's icon
and observed no browser HTTP requests to another origin. The resource gateway and gallery
suite passed 34 tests, and the frontend remote-options suite passed five tests.

Extension persistence across dev-container replacement and the web extension host remain open.

## ESLint diagnostics and reload

ESLint 3.0.34 passed in Chrome against the Code - OSS server in a disposable dev
container. CodeSPY downloaded the VSIX from Open VSX and verified its SHA-256 against
the curated pin. The workbench test used local gallery metadata from the pinned manifest
and an existing ESLint 9.39.5 library mounted read-only into the disposable workspace.

The Extensions view installed ESLint. After a browser reload, the extension used the
fixture's flat config and reported a `no-unused-vars` error in Problems. Editing and
saving the fixture cleared the diagnostic and persisted the updated file in the container
workspace. The same connected run passed the Prettier test. The remaining extension results are recorded below.

## Ruff diagnostics and reload

Ruff 2026.98.0 passed in Chrome with the Code - OSS extension host on the local ARM64
dev image. CodeSPY fetched the pinned VSIX from Open VSX and verified its SHA-256.
The package declares `alpine-arm64` and bundles Ruff 0.17.6. Its statically linked binary
ran in the tested ARM64 container. Other architectures have no qualification from this run.

After installation and a workbench reload, Ruff reported `F401` for an unused Python
import. Removing the import and saving the fixture cleared the diagnostic in Problems
and persisted the edited file. The test harness now gives its bounded scratch mount the
executable behavior already used by `DevContainerSandbox`, which Ruff needs to start
its bundled language server.

Prettier and Ruff passed in the three-extension run. ESLint timed out while waiting
for the workbench to become ready after reload, then passed when run separately
with the same scratch configuration. The gallery suite passed 17 tests.

## YAML schema validation and reload

YAML 2.1.2026121008 passed in Chrome against the Code - OSS extension host in a
disposable dev container. The Open VSX package matched CodeSPY's SHA-256 pin. The
test served the verified package with local metadata and disabled the remote schema
store and extension telemetry for the fixture.

The Extensions view installed YAML. After workbench reload the YAML language server
read the workspace JSON Schema referenced by the document. Problems showed a type
error for a string where the schema required an integer. Editing the value to an
integer and saving cleared the diagnostic and persisted the file.

## Even Better TOML and vscode-icons

Even Better TOML 0.21.2 and vscode-icons 13.0.0 both passed their local Chrome
feature tests with a disposable Code - OSS dev container. The downloaded Open VSX
packages matched their curated SHA-256 pins.

- Even Better TOML installed through the Extensions view. After reload, its
  **TOML: Copy as JSON** command converted the selected workspace TOML to the expected
  JSON object. The fixture disabled the remote schema catalog. Document formatting
  remains open because the workbench reported no formatter for the remote TOML file.
- vscode-icons installed through the Extensions view. After reload, selecting its
  file icon theme made Explorer load the TypeScript SVG successfully through the
  authenticated session gateway. The workbench made no off-origin HTTP requests
  during the test.

All six curated pins now have at least one verified feature in the local dev
environment. This coverage still leaves TOML document formatting, other native
architectures, persistence across dev-container replacement, and standalone browser
extension-host qualification open.

A subsequent Chrome probe installed the same pinned TOML VSIX directly into the
real, network-disabled dev container and disabled remote schema catalogs in the
workbench defaults. The editor recognized the document as TOML and displayed
the extension's schema status, but Format Document still reported no formatter
and left the file unchanged. The temporary probe configuration was removed.
TOML-to-JSON remains the verified feature for this pin.

## Cached extension regression

Chrome exercised all six curated packages across two local runs. Prettier, Ruff, YAML, TOML conversion, and themed icons passed in the first run. ESLint passed separately with `ESLINT_FIXTURE=1`, which mounts the installed frontend dependencies read-only in the disposable test container. Each VSIX matched its configured digest before the run.
