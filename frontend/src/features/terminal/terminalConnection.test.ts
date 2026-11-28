import { afterEach, expect, it, vi } from "vitest";
import {
  connectTerminal,
  describeClose,
  terminalUrl,
} from "./terminalConnection";

class FakeSocket {
  static OPEN = 1;
  readyState = 1;
  onopen: (() => void) | null = null;
  static CONNECTING = 0;
  binaryType = "";
  sent: (string | Uint8Array)[] = [];
  onmessage: ((e: MessageEvent) => void) | null = null;
  onclose: ((e: CloseEvent) => void) | null = null;
  closed = false;
  constructor(public url: string) {}
  send(data: string | Uint8Array) {
    this.sent.push(data);
  }
  close() {
    this.closed = true;
  }
  say(data: string | ArrayBuffer) {
    this.onmessage?.({ data } as MessageEvent);
  }
  drop(code: number) {
    this.onclose?.({ code } as CloseEvent);
  }
}

afterEach(() => vi.unstubAllGlobals());

function start() {
  vi.stubGlobal("WebSocket", FakeSocket);
  const socket = { current: null as FakeSocket | null };
  const events = {
    output: [] as string[],
    exits: [] as unknown[],
    problems: [] as string[],
  };
  const connection = connectTerminal({
    sessionId: "abc",
    cols: 100,
    rows: 30,
    onOutput: (b) => events.output.push(new TextDecoder().decode(b)),
    onExit: (e) => events.exits.push(e),
    onProblem: (p) => events.problems.push(p),
    socket: (url) => (socket.current = new FakeSocket(url)) as never,
  });
  return { socket: socket.current!, events, connection };
}

it("connects to the session's terminal with the window size", () => {
  expect(terminalUrl("a b", 80, 24)).toMatch(
    /^wss?:\/\/[^/]+\/api\/v1\/agent-sessions\/a%20b\/terminal\?cols=80&rows=24$/,
  );
  expect(start().socket.url).toContain("cols=100&rows=30");
});

it("passes output through, sends keys as bytes and resizes as JSON", () => {
  const { socket, events, connection } = start();
  socket.say(new TextEncoder().encode("hello é").buffer as ArrayBuffer);
  expect(events.output).toEqual(["hello é"]);
  connection.send("ls\r");
  connection.resize(120, 40);
  expect(new TextDecoder().decode(socket.sent[0] as Uint8Array)).toBe("ls\r");
  expect(JSON.parse(socket.sent[1] as string)).toEqual({
    type: "resize",
    cols: 120,
    rows: 40,
  });
});

it("reports the exit message once, and a close after it is not a problem", () => {
  const { socket, events } = start();
  socket.say(JSON.stringify({ type: "exit", code: 3, ended_by: null }));
  socket.drop(1000);
  expect(events.exits).toEqual([{ code: 3, endedBy: null }]);
  expect(events.problems).toEqual([]);
});

it("explains a close without an exit message, and ignores junk text", () => {
  const { socket, events } = start();
  socket.say("not json");
  socket.drop(4429);
  expect(events.problems).toEqual([describeClose(4429)]);
  expect(describeClose(4429)).toMatch(/most terminals/);
  expect(describeClose(1008)).toMatch(/refused/);
  expect(describeClose(1006)).toMatch(/lost/);
});

it("does not send on a socket that is not open, and close ends quietly", () => {
  const { socket, events, connection } = start();
  socket.readyState = 3;
  connection.send("x");
  connection.resize(1, 1);
  expect(socket.sent).toEqual([]);
  connection.close();
  socket.drop(1005);
  expect(socket.closed).toBe(true);
  expect(events.problems).toEqual([]);
});

it("keeps keys typed while the connection opens and sends them first, in order", () => {
  const { socket, connection } = start();
  socket.readyState = 0;
  connection.send("l");
  connection.send("s");
  expect(socket.sent).toEqual([]);
  socket.readyState = 1;
  socket.onopen?.();
  connection.send("\r");
  expect(
    socket.sent.map((b) => new TextDecoder().decode(b as Uint8Array)),
  ).toEqual(["l", "s", "\r"]);
});
