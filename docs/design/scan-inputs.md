# Scan inputs in the worker and API: design

Status: implemented with the owner's choices (advisory bundle from an optional file, native-only without it; loader before the image build). One change from the first draft: the API starts no containers, so the manifest is read from the image once by `python -m app.scanners.inputs --image sha256:... --out scan-inputs.json` (run where Docker exists); both processes load that file and the worker re-proves it against the image at startup.

## What a scan needs today
`LocalScanCapabilities` (`backend/app/services/scan_capabilities.py`) is the one place a scan gets its inputs. It already exists and is tested (`test_scan_native.py`, `test_scan_capabilities.py`); only the production wiring is missing. Its inputs:

| Input | Where it can come from | Needs an owner decision? |
|---|---|---|
| Pinned scanner image ID | a setting, as for the other images | no |
| Runtime manifest (tools, versions, artifact and rule hashes, rule ids) | **the image itself**: the existing `identities` launch mode prints it (this is how `test_scan_native.py` gets it). No host copy of Semgrep or Gitleaks is needed | no |
| Finding catalog | **derived**: `reviewed_catalog(profiles)` from the manifest's profiles. Deterministic, so the digest a client sends can be recomputed | no |
| Container controller and an owned directory per scan | the Docker controller already used for index; one new owned directory per scan under the sandbox root | no |
| Advisory bundle (offline package-vulnerability answers, each valid for 7 days) | **external data nobody produces yet** | **yes** |
| Scan defaults the API offers (`ScanConfigV1` template) | derived from the manifest profiles, the catalog digest and, when present, the bundle digest | no |

Two consumers need the same inputs. The worker runs scans (Docker). The API only validates a requested configuration and offers defaults (no Docker): it needs the same manifest, catalog and bundle digests but not the controller, so the loader returns a metadata-only view for the API and the Docker-backed one for the worker.

## Proposed shape
1. `app/scanners/inputs.py`: `load_scan_inputs(settings)` returns an immutable `ScanInputs` (image ID, manifest, catalog, optional bundle, defaults). The manifest comes from one short `identities` run of the pinned image at startup, validated by `RuntimeManifest`. A mismatch between the image's reported `runtime_digest` and `CODESPY_SCAN_IMAGE` refuses to start.
2. Worker: `CODESPY_WORKER_OPERATIONS=scan` requires `CODESPY_SCAN_IMAGE`; builds `LocalScanCapabilities` with an ownership factory (a new owned directory per scan, restored and cleaned on restart as for index), `ScanOperation` and `FindingFinalizer`; startup runs `recover_owned()` first.
3. API: `scan_capabilities` and `scan_defaults` are set from the same inputs when `CODESPY_SCAN_IMAGE` is set, so `scan-configuration` stops answering `scanner_unavailable`. The API never starts containers.
4. Advisory bundle: loaded from a file when `CODESPY_ADVISORY_BUNDLE_FILE` is set, verified by `AdvisoryBundle` validation and its digest. Without it, scans are **native only** (Semgrep and Gitleaks); the dependency part of a configuration is simply not offered. A bundle older than seven days still loads, but its answers evaluate as stale (existing behaviour), so the UI says "stale", never "no vulnerabilities".
5. Tests: unit tests with fake controller (settings errors by name; manifest mismatch; defaults without a bundle; restart over an existing owned directory). The opt-in container test already covers the real scanner once an image exists.

## What stays outside this design
- **The scanner image is not built.** There is no `scripts/build_scanner_image.py`; the README says to build from a disposable context by hand, and calls the image "unqualified until owned Linux integration checks pass". A build script and one qualification run on Docker are a separate step.
- **Producing the advisory bundle** (where answers come from, who refreshes them, how often) needs a network fetcher and a data-source choice; this design only loads a file.
- Worker image has no `docker` CLI (same limit as admission, analysis and index).
- Activation of scan in a deployment is yours (image push, settings).
