# DE-5: network modes and the egress proxy (first slice)

Status: **partial** (2026-12-01). Code: `backend/app/adapters/sandbox/egress_proxy.py`, `DevContainerSandbox` (`egress=True`, `set_network`, `network_mode`), `backend/app/services/agent/network.py`,
`backend/app/api/network_routes.py`. The owner chose to build DE-5 (decision O69: modes `off` by default and `registries` on request, every change audited); `org` is not built.

## How it works
- Default, and without the feature: unchanged, the container has no network at all.
- With `egress=True` each session's container is started on a private Docker network of its own (`--internal`: no route out), with proxy variables pointing at `http://egress:3128` and `NO_PROXY=localhost,127.0.0.1,::1`. In mode **off** nothing answers at that name, so nothing is reachable.
  In mode **registries** a proxy container (the sandbox image, read-only, no capabilities, 128 MB, 128 pids) joins the session's network under the name `egress` and a second network that has a way out; the dev container itself still has no route of its own. Switching back to off removes the proxy.
  Each session has its own network and its own proxy, so one session cannot reach another's. Release removes the proxy and the network; `stop_org` (kill switch) stops proxies too.
- The proxy (standard library only, one file) is an HTTP CONNECT tunnel, no TLS interception. It allows a request only for `CONNECT <name>:<allowed port>` (443) where the name is on the allowlist (the plan's registries and Git hosts; exact or `*.suffix`;
  an address literal is never allowed even if listed) and every address the name resolves to, looked up by the proxy, is public (loopback, private, link-local including 169.254.169.254, carrier-grade NAT, multicast, reserved, IPv4-mapped
  private addresses are refused; one bad answer refuses the whole name). It connects to the address it checked, so a name that changes its answer between lookups cannot redirect it (DNS rebinding). Each tunnel is one JSON log line: time, session, host, bytes each way, seconds, verdict; never paths, headers or content.
- API: `GET` and `PUT /api/v1/agent-sessions/{id}/network` (`{"mode": "off" | "registries"}`), the session's owner with the terminal capability only; each real change writes the audit entry `network.mode_changed` (from, to).

## Verified
- 22 proxy tests (real sockets, no network): host rules, a table of non-public addresses (refused) and public ones (allowed), a tunnel with byte counts and a log line holding no path or credentials, 405, wrong port, unlisted name, address literal, `localhost`, the metadata address,
  a listed name that resolves to a private or metadata address, one public plus one private answer, no answer, DNS failure (502), garbage request (400), and the rebinding case (one lookup, the tunnel uses its answer).
- Real Docker (3 tests, always on): off reaches nothing and nobody answers at the proxy name; registries: no direct route out, the proxy answers and refuses `example.com`, `169.254.169.254`, `localhost` and port 80 even for a registry; the proxy variables are set; off again closes the proxy; a second
  session cannot see the first's proxy; release removes the proxy and the network; without the feature the container keeps `NetworkMode none` and modes are refused. One more test with the internet (`CODESPY_TEST_INTERNET=1`, passed here): `pip download six` fails in off and
  the wheel arrives through the proxy in registries.
- 3 route tests (fake service) and a journey test on a real container at the current schema (switching changes the container's proxy variable, no-op switches add no audit entry, `org` is refused, the audit trail reads `registries` then `off`). Security suite and capability matrix pass; baseline updated.

## Not done (differs from the plan's DE-5)
- **No `org` mode** (needs a store for an organisation's allowlist and an admin route); `open-vsx.org` is not in the list (the gallery proxy is P24).
- **Agent commands with network:** the agent's commands run in the same container and see the session's mode; a per-command approval card "this command will have network access to package registries" is **not** built, nor is the status-bar indicator or any UI.
- `npm install` was not tried (only `pip`); `go`, `cargo` and `mise` downloads through the proxy were not tried; tools that ignore the proxy variables simply fail in off and registries alike.
- Only local Docker: no ECS service, and the hosted proxy needs its own image (the local one runs the sandbox image with the script mounted). Logs go to the proxy container's log (1 MB), not to a store, and feed nothing (HB-9) yet.
- DNS: the dev container cannot resolve names itself (names go to the proxy); a tool that resolves first then connects directly will fail by design.
- Host names in the allowlist were taken from the plan and exercised only for `pypi.org` and `files.pythonhosted.org`; they were not all verified.
