import { create } from "zustand";
import type { AgentEvent } from "../protocol";
import { clearResync, reduceAgentEvent } from "./reduceAgentEvent";
import type { ConnectionStatus } from "./sessionConnection";
import { emptyView, type AgentViewModel } from "./viewModel";

interface AgentSessionsState {
  /** One event-derived view per session the client has opened. Server state, not preferences. */
  sessions: Record<string, AgentViewModel>;
  /** How each session's stream is doing, for the "Reconnecting…" banner. */
  connections: Record<string, ConnectionStatus>;
  setConnection: (sessionId: string, status: ConnectionStatus) => void;
  apply: (sessionId: string, events: readonly AgentEvent[]) => void;
  markSynced: (sessionId: string) => void;
  forget: (sessionId: string) => void;
  clear: () => void;
}

export const useAgentSessions = create<AgentSessionsState>((set) => ({
  sessions: {},
  connections: {},
  setConnection: (sessionId, status) =>
    set((state) => ({
      connections: { ...state.connections, [sessionId]: status },
    })),
  apply: (sessionId, events) =>
    set((state) => {
      const before = state.sessions[sessionId] ?? emptyView(sessionId);
      const after = events.reduce(reduceAgentEvent, before);
      if (after === before && state.sessions[sessionId]) return state;
      return { sessions: { ...state.sessions, [sessionId]: after } };
    }),
  markSynced: (sessionId) =>
    set((state) => {
      const view = state.sessions[sessionId];
      if (!view) return state;
      const next = clearResync(view);
      return next === view
        ? state
        : { sessions: { ...state.sessions, [sessionId]: next } };
    }),
  forget: (sessionId) =>
    set((state) => {
      const rest = { ...state.sessions };
      delete rest[sessionId];
      return { sessions: rest };
    }),
  clear: () => set({ sessions: {}, connections: {} }),
}));

export function selectSession(sessionId: string) {
  return (state: AgentSessionsState): AgentViewModel | undefined =>
    state.sessions[sessionId];
}

// Signing out, losing access or switching user clears everything the client holds of any conversation.
if (typeof window !== "undefined")
  window.addEventListener("codespy:private-data-clear", () =>
    useAgentSessions.getState().clear(),
  );
