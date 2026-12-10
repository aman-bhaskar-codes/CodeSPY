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
