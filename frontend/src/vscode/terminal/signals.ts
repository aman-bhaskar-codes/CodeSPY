/**
 * What a signal asked of the terminal becomes on a pseudo-terminal: the shell's terminal driver turns these
 * control characters into the signal for the foreground process, exactly as typing them would. Any other signal
 * cannot be sent through a keyboard, so it is left alone (a person ends the shell with the Kill button instead).
 */
const KEYS: Readonly<Record<string, string>> = {
  SIGINT: "\x03",
  SIGQUIT: "\x1c",
  SIGTSTP: "\x1a",
};

export function signalKeys(signal: string): string | null {
  return KEYS[signal.toUpperCase()] ?? null;
}

/** Calls `fn` with the latest arguments once calls have stopped for `ms`; a window being dragged sends one resize. */
export function debounce<A extends unknown[]>(
  fn: (...args: A) => void,
  ms: number,
  timers: {
    set: (f: () => void, ms: number) => unknown;
    clear: (id: unknown) => void;
  } = {
    set: (f, t) => setTimeout(f, t),
    clear: (id) => clearTimeout(id as ReturnType<typeof setTimeout>),
  },
): (...args: A) => void {
  let pending: unknown = null;
  return (...args: A) => {
    if (pending !== null) timers.clear(pending);
    pending = timers.set(() => {
      pending = null;
      fn(...args);
    }, ms);
  };
}
