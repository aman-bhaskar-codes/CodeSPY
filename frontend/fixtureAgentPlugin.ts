import type { IncomingMessage, ServerResponse } from "node:http";
import type { Plugin } from "vite";
import {
  CodingScenario,
  ScenarioRefusal,
} from "./src/features/agent/fake/codingScenario";
import { FakeAgent } from "./src/features/agent/fake/fakeAgent";
import { toSseFrame } from "./src/features/agent/fake/fakeEventSource";
import type { AgentEvent } from "./src/features/agent/protocol";
import happyPath from "./src/features/agent/fixtures/happy-path.json";
import crashResume from "./src/features/agent/fixtures/crash-resume.json";
import rejection from "./src/features/agent/fixtures/rejection.json";

const RECORDED: Record<string, { session_id: string; events: AgentEvent[] }> = {
  "happy-path": happyPath as never,
  rejection: rejection as never,
  "crash-resume": crashResume as never,
};
const CODING_ID = "10000000-0000-4000-8000-0000000000c1";
const API =
  /^\/api\/v1\/agent-sessions\/([^/]+)\/(events|stream|messages|interrupt|cancel|mode|approvals\/[^/]+|patches\/[^/]+)$/;

/**
 * Serves a scripted agent from the fixture dev server, with the routes and frames of the real one.
 * Control routes (fixture server only): `POST /__fake-agent/start/<name>` begins a script (a recorded
 * session, or `coding` for the interactive one), `POST /__fake-agent/disconnect` cuts open streams,
 * `POST /__fake-agent/reset` sends `stream.reset`.
 */
export function fixtureAgent(stepMs = 40): Plugin {
  const agents = new Map<string, FakeAgent>();
  const scenarios = new Map<string, CodingScenario>();
  const timers = new Map<string, ReturnType<typeof setInterval>>();
  const sockets = new Set<ServerResponse>();

  const pump = (id: string) => {
    clearInterval(timers.get(id));
    timers.set(
      id,
      setInterval(() => {
        agents.get(id)?.step();
      }, stepMs),
    );
  };

  const json = (res: ServerResponse, status: number, body: unknown) => {
    res.statusCode = status;
    res.setHeader("content-type", "application/json");
    res.end(JSON.stringify(body));
  };

  const readJson = (req: IncomingMessage): Promise<Record<string, unknown>> =>
    new Promise((resolve) => {
      let raw = "";
      req.on("data", (chunk) => (raw += chunk));
      req.on("end", () => {
        try {
          resolve(raw ? (JSON.parse(raw) as Record<string, unknown>) : {});
        } catch {
          resolve({});
        }
      });
    });

  return {
    name: "codespy-fixture-agent",
    configureServer(server) {
      server.middlewares.use(
        (req: IncomingMessage, res: ServerResponse, next) => {
          const url = new URL(req.url ?? "/", "http://fixture.invalid");
          const control =
            /^\/__fake-agent\/(start|disconnect|reset)(?:\/([\w-]+))?$/.exec(
              url.pathname,
            );
          if (control && req.method === "POST") {
            const [, action, name] = control;
            if (action === "start") {
              if (name === "coding") {
                const scenario = new CodingScenario(CODING_ID);
                scenarios.set(CODING_ID, scenario);
                agents.set(CODING_ID, scenario.agent);
                pump(CODING_ID);
                return json(res, 202, { session_id: CODING_ID });
              }
              const script = RECORDED[name ?? ""];
              if (!script) return json(res, 404, { code: "unknown_script" });
              agents.set(
                script.session_id,
                new FakeAgent(script.events, { gateApprovals: true }),
              );
              pump(script.session_id);
              return json(res, 202, { session_id: script.session_id });
            }
            for (const agent of agents.values()) {
              if (action === "disconnect") agent.disconnectAll();
              else agent.reset("replay_limit");
            }
            if (action === "disconnect") for (const s of sockets) s.destroy();
            return json(res, 202, {});
          }
          if (
            url.pathname === "/api/v1/agent-sessions" &&
            req.method === "POST"
          ) {
            // Starting a session: the fixture server answers with the interactive scripted one.
            const scenario = new CodingScenario(CODING_ID);
            scenarios.set(CODING_ID, scenario);
            agents.set(CODING_ID, scenario.agent);
            pump(CODING_ID);
            return json(res, 201, {
              id: CODING_ID,
              mode: "act",
              status: "idle",
            });
          }
          const match = API.exec(url.pathname);
          if (!match) return next();
          const [, id, route] = match as unknown as [string, string, string];
          const agent = agents.get(id);
          if (!agent)
            return json(res, 404, { code: "agent_session_unavailable" });
          const scenario = scenarios.get(id);

          if (route === "events" && req.method === "GET") {
            const after = Number(url.searchParams.get("after") ?? 0);
            const limit = Number(url.searchParams.get("limit") ?? 200);
            return json(res, 200, { items: agent.eventsAfter(after, limit) });
          }
          if (route === "stream" && req.method === "GET") {
            const header = Number(req.headers["last-event-id"] ?? 0);
            const after = url.searchParams.has("after")
              ? Number(url.searchParams.get("after"))
              : header;
            res.writeHead(200, {
              "content-type": "text/event-stream",
              "cache-control": "no-cache",
              connection: "keep-alive",
            });
            sockets.add(res);
            for (const event of agent.eventsAfter(after))
              res.write(toSseFrame(event));
            const off = agent.subscribe((event) =>
              res.write(toSseFrame(event)),
            );
            const heartbeat = setInterval(() => res.write(": hb\n\n"), 15000);
            req.on("close", () => {
              off();
              clearInterval(heartbeat);
              sockets.delete(res);
            });
            return;
          }
          if (req.method !== "POST")
            return json(res, 405, { code: "method_not_allowed" });

          void (async () => {
            const body = await readJson(req);
            try {
              if (route.startsWith("approvals/")) {
                const approvalId = route.slice("approvals/".length);
                if (scenario) {
                  scenario.resolveApproval(approvalId, {
                    decision:
                      body.decision === "rejected" ? "rejected" : "approved",
                    scope:
                      body.scope === "session_rule" ? "session_rule" : "once",
                    rule: typeof body.rule === "string" ? body.rule : null,
                  });
                } else if (!agent.resolveApproval(approvalId)) {
                  throw new ScenarioRefusal(409, "invalid_transition");
                }
                return json(res, 200, {
                  approval_id: approvalId,
                  status:
                    body.decision === "rejected" ? "rejected" : "approved",
                });
              }
              if (!scenario)
                return json(res, 405, {
                  code: "not_supported_for_this_script",
                });
              if (route === "messages") {
                const key = String(req.headers["idempotency-key"] ?? "");
                if (!key)
                  return json(res, 422, { code: "idempotency_key_required" });
                return json(
                  res,
                  202,
                  scenario.sendMessage(String(body.text ?? ""), key),
                );
              }
              if (route.startsWith("patches/")) {
                scenario.decidePatch(route.slice("patches/".length), {
                  decision: body.decision === "reject" ? "reject" : "apply",
                  hunks: Array.isArray(body.hunks)
                    ? (body.hunks as string[])
                    : null,
                });
                return json(res, 200, {});
              }
              if (route === "interrupt") {
                scenario.interrupt();
                return json(res, 202, {});
              }
              if (route === "cancel") {
                scenario.cancel();
                return json(res, 202, {});
              }
              return json(res, 200, { mode: body.mode });
            } catch (error) {
              if (error instanceof ScenarioRefusal)
                return json(res, error.status, { code: error.code });
              throw error;
            }
          })();
        },
      );
    },
  };
}
