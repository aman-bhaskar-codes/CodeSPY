import { ApiError } from "../../api/client";

export interface CommandProblem {
  /** What to tell the person, in plain words. */
  message: string;
  /** For a 429: how long to hold off sending, in seconds. */
  retryAfter?: number;
  /** The session is out of reach for good (signed out, no access, gone): stop trying. */
  fatal: boolean;
  /** The session moved on without the client (409): reload what it holds. */
  stale: boolean;
}

/** Turns what a command or a fetch threw into one message and what the panel should do about it. */
const BY_CODE: Record<string, string> = {
  sensitive_path: "Credential files are not opened or changed here.",
  file_not_found: "That file does not exist in the workspace.",
  file_too_large: "That file is larger than 1 MiB and cannot be edited here.",
  not_text: "That file is not text and cannot be edited here.",
  path_rejected: "That path is not allowed in the workspace.",
  restore_in_progress: "A restore is running. Try again in a moment.",
};

export function describeProblem(error: unknown): CommandProblem {
  if (error instanceof ApiError) {
    const known = BY_CODE[error.code];
    if (known) return { message: known, fatal: false, stale: false };
    switch (error.status) {
      case 401:
        return {
          message: "You have been signed out. Sign in again to continue.",
          fatal: true,
          stale: false,
        };
      case 403:
        return {
          message: "You do not have access to this session.",
          fatal: true,
          stale: false,
        };
      case 404:
        return {
          message: "This session no longer exists.",
          fatal: true,
          stale: false,
        };
      case 409:
        return {
          message:
            "The agent has moved on, so that no longer applies. The panel is refreshing.",
          fatal: false,
          stale: true,
        };
      case 429:
        return {
          message: error.retryAfter
            ? `Too many requests. Try again in ${error.retryAfter} seconds.`
            : "Too many requests. Try again in a moment.",
          retryAfter: error.retryAfter,
          fatal: false,
          stale: false,
        };
      case 400:
      case 413:
      case 422:
        return {
          message: "The server did not accept that request.",
          fatal: false,
          stale: false,
        };
      default:
        return {
          message: "The server could not take that request. Try again.",
          fatal: false,
          stale: false,
        };
    }
  }
  return {
    message:
      "The server could not be reached. Check the connection and try again.",
    fatal: false,
    stale: false,
  };
}
