const uuid = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/** The session named in the address (`?agent=<id>`): an identifier only, never content. */
export function agentIdFromLocation(
  href: string = window.location.href,
): string | null {
  const value = new URL(href).searchParams.get("agent");
  return value && uuid.test(value) ? value : null;
}
