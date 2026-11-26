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
export function describeProblem(error: unknown): CommandProblem {
  if (error instanceof ApiError) {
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
