import { describe, expect, it, vi } from "vitest";
import { debounce, signalKeys } from "./signals";

describe("signals on a pseudo-terminal", () => {
  it("maps the signals a keyboard can send, in any case", () => {
    expect(signalKeys("SIGINT")).toBe("\x03");
    expect(signalKeys("sigtstp")).toBe("\x1a");
    expect(signalKeys("SIGQUIT")).toBe("\x1c");
  });
  it("leaves the others alone", () => {
    expect(signalKeys("SIGKILL")).toBeNull();
    expect(signalKeys("")).toBeNull();
  });
});

describe("debounce", () => {
  it("runs once, with the last arguments, after calls stop", () => {
    vi.useFakeTimers();
    const fn = vi.fn();
    const slow = debounce(fn, 100);
    slow(1);
    slow(2);
    vi.advanceTimersByTime(99);
    expect(fn).not.toHaveBeenCalled();
    slow(3);
    vi.advanceTimersByTime(100);
    expect(fn).toHaveBeenCalledTimes(1);
    expect(fn).toHaveBeenCalledWith(3);
    vi.useRealTimers();
  });
});
