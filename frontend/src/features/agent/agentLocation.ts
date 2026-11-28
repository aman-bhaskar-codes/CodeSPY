const uuid = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/** The session named in the address (`?agent=<id>`): an identifier only, never content. */
export function agentIdFromLocation(
  href: string = window.location.href,
): string | null {
  const value = new URL(href).searchParams.get("agent");
  return value && uuid.test(value) ? value : null;
}

/** Opens a session (or, with `null`, the sessions list) by changing the address, which the workbench follows. */
export function showAgentSession(id: string | null): void {
  const url = new URL(window.location.href);
  if (id) url.searchParams.set("agent", id);
  else url.searchParams.delete("agent");
  window.history.pushState(window.history.state, "", url);
  window.dispatchEvent(new PopStateEvent("popstate"));
}
