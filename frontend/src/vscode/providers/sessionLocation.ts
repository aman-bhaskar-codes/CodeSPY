export interface NamedSession {
  sessionId: string;
  repositoryId: string;
  snapshotId: string;
}

/** What the address names: `?session=&repo=&snapshot=`. Absent means the fixture file systems. */
export function sessionFromLocation(search: string): NamedSession | null {
  const q = new URLSearchParams(search);
  const [sessionId, repositoryId, snapshotId] = [
    "session",
    "repo",
    "snapshot",
  ].map((k) => q.get(k));
  const uuid =
    /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
  return sessionId &&
    repositoryId &&
    snapshotId &&
    [sessionId, repositoryId, snapshotId].every((v) => uuid.test(v))
    ? { sessionId, repositoryId, snapshotId }
    : null;
}
