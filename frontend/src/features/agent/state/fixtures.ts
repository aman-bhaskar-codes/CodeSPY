import crashResume from "../fixtures/crash-resume.json";
import happyPath from "../fixtures/happy-path.json";
import rejection from "../fixtures/rejection.json";
import type { AgentEvent } from "../protocol";

export interface RecordedSession {
  name: string;
  session_id: string;
  events: AgentEvent[];
}

export const RECORDED: Record<string, RecordedSession> = {
  "happy-path": happyPath as unknown as RecordedSession,
  rejection: rejection as unknown as RecordedSession,
  "crash-resume": crashResume as unknown as RecordedSession,
};
