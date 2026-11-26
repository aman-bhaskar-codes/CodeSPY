import type { IncomingMessage, ServerResponse } from "node:http";
import type { Plugin } from "vite";
import { FakeAgent } from "./src/features/agent/fake/fakeAgent";
import { toSseFrame } from "./src/features/agent/fake/fakeEventSource";
import type { AgentEvent } from "./src/features/agent/protocol";
import happyPath from "./src/features/agent/fixtures/happy-path.json";
import crashResume from "./src/features/agent/fixtures/crash-resume.json";
import rejection from "./src/features/agent/fixtures/rejection.json";

const SCRIPTS: Record<string, { session_id: string; events: AgentEvent[] }> = {
  "happy-path": happyPath as never,
  rejection: rejection as never,
  "crash-resume": crashResume as never,
};
const API =
  /^\/api\/v1\/agent-sessions\/([^/]+)\/(events|stream|approvals\/[^/]+)$/;

/**
 * Serves a scripted agent from the fixture dev server, with the routes and frames of the real one.
 * Control routes (fixture server only): `POST /__fake-agent/start/<name>` begins a script,
 * `POST /__fake-agent/disconnect` cuts open streams, `POST /__fake-agent/reset` sends `stream.reset`.
 */
export function fixtureAgent(stepMs = 40): Plugin {
  const agents = new Map<string, FakeAgent>();
  const timers = new Map<string, ReturnType<typeof setInterval>>();
  const sockets = new Set<ServerResponse>();

  const pump = (id: string) => {
    clearInterval(timers.get(id));
    timers.set(
      id,
      setInterval(() => {
        const agent = agents.get(id);
        if (!agent || !agent.step()) {
          if (agent?.finished) clearInterval(timers.get(id));
        }
      }, stepMs),
    );
  };

  const json = (res: ServerResponse, status: number, body: unknown) => {
    res.statusCode = status;
    res.setHeader("content-type", "application/json");
    res.end(JSON.stringify(body));
  };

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
              const script = SCRIPTS[name ?? ""];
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
          const match = API.exec(url.pathname);
          if (!match) return next();
          const [, id, route] = match as unknown as [string, string, string];
          const agent = agents.get(id);
          if (!agent)
            return json(res, 404, { code: "agent_session_unavailable" });

          if (route === "events" && req.method === "GET") {
            const after = Number(url.searchParams.get("after") ?? 0);
            const limit = Number(url.searchParams.get("limit") ?? 200);
            return json(res, 200, { items: agent.eventsAfter(after, limit) });
          }
          if (route.startsWith("approvals/") && req.method === "POST") {
            const approvalId = route.slice("approvals/".length);
            if (!agent.resolveApproval(approvalId))
              return json(res, 409, { code: "invalid_transition" });
            return json(res, 200, {
              approval_id: approvalId,
              status: "approved",
            });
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
          return json(res, 405, { code: "method_not_allowed" });
        },
      );
    },
  };
}
