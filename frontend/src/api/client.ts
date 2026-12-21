import type {
  SessionV1,
  RepositoryPageV1,
  SubmissionRecordV1,
  JobRecordV2,
  JobRecordV3,
  StructuralSummaryV1,
  StructuralSectionPageV1,
  InventoryPageV1,
  FileFactsV1,
  AnalysisAcceptedV1,
  ArchitectureReportV1,
  ArchitectureGraphPageV1,
  ArchitectureReportRefV1,
  ArchitectureShardsV1,
  ArchitectureNarrativeV1,
  ArchitectureTemplatesV1,
  RuleCheckV1,
  RepositoryReportV1,
  BinarySnapshotSummaryV1,
  BinaryFilePageV1,
  BinaryFileOverviewV1,
  BinaryBytesWindowV1,
  BinaryPartPageV1,
  BinaryReportMarkdownV1,
  BundleFactsV1,
  BundleListV1,
} from "./generated/types.gen";

export type BinaryPart = BinaryPartPageV1["part"];

export type ArchitectureRuleSet = {
  schema_version?: 1;
  rules: {
    name: string;
    kind: "forbidden" | "layers" | "independence";
    groups: string[][];
    allow_indirect?: boolean;
  }[];
};

export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    /** Seconds the server asked the client to wait (a 429's `Retry-After`), when it said. */
    readonly retryAfter?: number,
    /** The error answer's fields, for the few that carry more than a code (a save conflict names the other author). */
    readonly body: Record<string, unknown> = {},
  ) {
    super(code);
  }
}

function retryAfterSeconds(response: Response): number | undefined {
  const value = Number(response.headers.get("Retry-After"));
  return Number.isFinite(value) && value > 0 ? Math.ceil(value) : undefined;
}
let accessRevision = 0;
/** Invalidate responses initiated under the previous workspace identity. */
export function invalidateAccessResponses() {
  accessRevision += 1;
}
export async function request<T>(
  path: string,
  options: RequestInit = {},
): Promise<T> {
  const revision = accessRevision;
  const response = await fetch(`/api/v1${path}`, {
    ...options,
    credentials: "same-origin",
    redirect: "error",
  });
  if (revision !== accessRevision)
    throw new ApiError(409, "access_context_changed");
  if (!response.ok) {
    if (
      typeof window !== "undefined" &&
      path !== "/session" &&
      response.status === 401
    )
      window.dispatchEvent(new Event("codespy:access-required"));
    const value = (await response.json().catch(() => ({}))) as Record<
      string,
      unknown
    >;
    throw new ApiError(
      response.status,
      typeof value.code === "string" ? value.code : "request_failed",
      retryAfterSeconds(response),
      value,
    );
  }
  const value = response.status === 204 ? undefined : await response.json();
  if (revision !== accessRevision)
    throw new ApiError(409, "access_context_changed");
  return value as T;
}
const reportsPath = (repoId: string, snapshotId: string) =>
  `/repositories/${repoId}/snapshots/${snapshotId}/architecture-reports`;

const binaryPath = (repoId: string, snapshotId: string) =>
  `/repositories/${repoId}/snapshots/${snapshotId}/binary-facts`;

const bundlePath = (repoId: string, snapshotId: string) =>
  `/repositories/${repoId}/snapshots/${snapshotId}/bundle-facts`;

async function orNull<T>(value: Promise<T>): Promise<T | null> {
  try {
    return await value;
  } catch (error) {
    if (error instanceof ApiError && error.status === 404) return null;
    throw error;
  }
}

export const api = {
  binarySummary: (repoId: string, snapshotId: string) =>
    orNull(request<BinarySnapshotSummaryV1>(binaryPath(repoId, snapshotId))),
  binaryFiles: (repoId: string, snapshotId: string, after?: string) =>
    request<BinaryFilePageV1>(
      `${binaryPath(repoId, snapshotId)}/files?limit=100${
        after ? `&after=${encodeURIComponent(after)}` : ""
      }`,
    ),
  binaryOverview: (repoId: string, snapshotId: string, fileId: string) =>
    request<BinaryFileOverviewV1>(
      `${binaryPath(repoId, snapshotId)}/files/${fileId}`,
    ),
  binaryPart: (
    repoId: string,
    snapshotId: string,
    fileId: string,
    part: BinaryPart,
    offset: number,
  ) =>
    request<BinaryPartPageV1>(
      `${binaryPath(repoId, snapshotId)}/files/${fileId}/${part}?offset=${offset}&limit=100`,
    ),
  binaryBytes: (
    repoId: string,
    snapshotId: string,
    fileId: string,
    offset: number,
  ) =>
    request<BinaryBytesWindowV1>(
      `${binaryPath(repoId, snapshotId)}/files/${fileId}/bytes?offset=${offset}&length=4096`,
    ),
  bundleList: (repoId: string, snapshotId: string) =>
    request<BundleListV1>(`${bundlePath(repoId, snapshotId)}`),
  bundleFacts: (repoId: string, snapshotId: string, fileId: string) =>
    request<BundleFactsV1>(`${bundlePath(repoId, snapshotId)}/files/${fileId}`),
  binaryReportMarkdown: (repoId: string, snapshotId: string) =>
    request<BinaryReportMarkdownV1>(
      `${binaryPath(repoId, snapshotId)}/report/markdown`,
    ),
  binaryAnalyze: (
    repoId: string,
    snapshotId: string,
    csrf: string,
    key?: string,
  ) =>
    request<AnalysisAcceptedV1>(`/repositories/${repoId}/binary-facts`, {
      method: "POST",
      headers: mutationHeaders(csrf, key),
      body: JSON.stringify({ snapshot_id: snapshotId, include_prefixes: [] }),
    }),
  architectureStatus: (repoId: string, snapshotId: string) =>
    request<ArchitectureShardsV1>(`${reportsPath(repoId, snapshotId)}/prepare`),
  architecturePrepare: (repoId: string, snapshotId: string, csrf: string) =>
    request<ArchitectureShardsV1>(
      `${reportsPath(repoId, snapshotId)}/prepare`,
      {
        method: "POST",
        headers: mutationHeaders(csrf),
      },
    ),
  architectureBuild: (
    repoId: string,
    snapshotId: string,
    csrf: string,
    key: string,
  ) =>
    request<ArchitectureReportRefV1>(reportsPath(repoId, snapshotId), {
      method: "POST",
      headers: mutationHeaders(csrf, key),
      body: JSON.stringify({ request_key: key }),
    }),
  architectureLatest: async (repoId: string, snapshotId: string) => {
    try {
      return await request<ArchitectureReportRefV1>(
        `${reportsPath(repoId, snapshotId)}/latest`,
      );
    } catch (error) {
      if (error instanceof ApiError && error.status === 404) return null;
      throw error;
    }
  },
  architectureReport: (repoId: string, snapshotId: string, reportId: string) =>
    request<RepositoryReportV1>(
      `${reportsPath(repoId, snapshotId)}/${reportId}`,
    ),
  architectureGraph: (
    repoId: string,
    snapshotId: string,
    reportId: string,
    offset = 0,
    limit = 5000,
  ) =>
    request<ArchitectureGraphPageV1>(
      `${reportsPath(repoId, snapshotId)}/${reportId}/graph?offset=${offset}&limit=${limit}`,
    ),
  architectureRuleCheck: (
    repoId: string,
    snapshotId: string,
    reportId: string,
    rules: ArchitectureRuleSet,
    csrf: string,
  ) =>
    request<RuleCheckV1>(
      `${reportsPath(repoId, snapshotId)}/${reportId}/rule-check`,
      {
        method: "POST",
        headers: mutationHeaders(csrf),
        body: JSON.stringify(rules),
      },
    ),
  architectureNarrative: async (
    repoId: string,
    snapshotId: string,
    reportId: string,
  ) => {
    try {
      return await request<ArchitectureNarrativeV1>(
        `${reportsPath(repoId, snapshotId)}/${reportId}/narrative`,
      );
    } catch (error) {
      if (error instanceof ApiError && error.status === 404) return null;
      throw error;
    }
  },
  /** Creates the pinned narrative investigation and starts it; returns the investigation id. */
  architectureNarrativeStart: async (
    repoId: string,
    snapshotId: string,
    reportId: string,
    csrf: string,
  ) => {
    const key = crypto.randomUUID();
    const created = await request<{ id: string }>(
      `/repositories/${repoId}/investigations`,
      {
        method: "POST",
        headers: mutationHeaders(csrf, key),
        body: JSON.stringify({
          repository_id: repoId,
          snapshot_id: snapshotId,
          query: "Narrate the architecture report.",
          target_type: "architecture_report",
          mode: "report_narrative",
          architecture_report_id: reportId,
          depth: "standard",
          max_steps: 25,
        }),
      },
    );
    await request(
      `/repositories/${repoId}/investigations/${created.id}/execute`,
      {
        method: "POST",
        headers: mutationHeaders(csrf, `${key}-start`),
      },
    );
    return created.id;
  },
  architectureTemplates: () =>
    request<ArchitectureTemplatesV1>("/architecture-report-templates"),
  repositoryMetadata: (repoId: string, signal?: AbortSignal) =>
    request<import("./generated/types.gen").RepositoryListItemV1>(
      `/repositories/${repoId}/metadata`,
      { signal },
    ),
  logout: (csrf: string) =>
    request<void>("/session/logout", {
      method: "POST",
      headers: mutationHeaders(csrf),
    }),
  acquireGitHub: (repoId: string, ref: string, csrf: string, key: string) =>
    request<SubmissionRecordV1>(`/repositories/${repoId}/github-acquisitions`, {
      method: "POST",
      headers: mutationHeaders(csrf, key),
      body: JSON.stringify({ requested_ref: ref }),
    }),
  importGitHubUrl: (url: string, csrf: string, key: string) =>
    request<SubmissionRecordV1>("/github-imports", {
      method: "POST",
      headers: mutationHeaders(csrf, key),
      body: JSON.stringify({ url }),
    }),
  scanConfiguration: (
    repoId: string,
    snapshotId: string,
    signal?: AbortSignal,
  ) =>
    request<import("./generated/types.gen").ScanConfigurationV1>(
      `/repositories/${repoId}/snapshots/${snapshotId}/scan-configuration`,
      { signal },
    ),
  scanJob: (
    repoId: string,
    snapshotId: string,
    jobId: string,
    signal?: AbortSignal,
  ) =>
    request<import("./generated/types.gen").ScanJobRecordV4>(
      `/repositories/${repoId}/snapshots/${snapshotId}/scan-jobs/${jobId}`,
      { signal },
    ),
  cancelScan: (
    repoId: string,
    snapshotId: string,
    jobId: string,
    csrf: string,
    key: string,
  ) =>
    request<import("./generated/types.gen").ScanJobRecordV4>(
      `/repositories/${repoId}/snapshots/${snapshotId}/scan-jobs/${jobId}/cancel`,
      { method: "POST", headers: mutationHeaders(csrf, key) },
    ),
  retryScan: (
    repoId: string,
    snapshotId: string,
    jobId: string,
    csrf: string,
    key: string,
  ) =>
    request<import("./generated/types.gen").RetryScanResponseV3>(
      `/repositories/${repoId}/snapshots/${snapshotId}/scan-jobs/${jobId}/retry`,
      { method: "POST", headers: mutationHeaders(csrf, key) },
    ),
  createRepository: (
    body: import("./generated/types.gen").RepositoryCreate,
    csrf: string,
    key: string,
  ) =>
    request<import("./generated/types.gen").RepositoryRecord>("/repositories", {
      method: "POST",
      headers: mutationHeaders(csrf, key),
      body: JSON.stringify(body),
    }),
  modelAvailability: (repoId: string, signal?: AbortSignal) =>
    request<import("./generated/types.gen").ModelAvailabilityV1>(
      `/repositories/${repoId}/models`,
      { signal },
    ),
  session: (signal?: AbortSignal) => request<SessionV1>("/session", { signal }),
  repositories: (signal?: AbortSignal, cursor: string | null = null) =>
    request<RepositoryPageV1>(
      `/repositories${cursor ? `?after=${encodeURIComponent(cursor)}` : ""}`,
      { signal },
    ),
  job: (id: string, signal?: AbortSignal) =>
    request<JobRecordV2 | JobRecordV3>(`/jobs/${id}`, { signal }),
  submission: (id: string, signal?: AbortSignal) =>
    request<SubmissionRecordV1>(`/submissions/${id}`, { signal }),
  inventory: (
    id: string,
    cursor: string | null,
    signal?: AbortSignal,
    repositoryId?: string,
  ) =>
    request<InventoryPageV1>(
      `/snapshots/${id}/inventory?limit=50${cursor ? `&after=${encodeURIComponent(cursor)}` : ""}${repositoryId ? `&repository_id=${encodeURIComponent(repositoryId)}` : ""}`,
      { signal },
    ),
  createAnalysis: (
    repoId: string,
    snapshotId: string,
    csrf: string,
    key?: string,
    includePrefixes?: string[],
  ) =>
    request<AnalysisAcceptedV1>(`/repositories/${repoId}/analyses`, {
      method: "POST",
      headers: mutationHeaders(csrf, key),
      body: JSON.stringify({
        snapshot_id: snapshotId,
        include_prefixes: includePrefixes ?? [],
        profile: "structural-small-v1",
      }),
    }),
  analysisReport: (repoId: string, runId: string, signal?: AbortSignal) =>
    request<StructuralSummaryV1>(
      `/repositories/${repoId}/analyses/${runId}/report`,
      { signal },
    ).then((value) => hydrateReport(repoId, value, signal)),
  snapshotStructuralReport: (
    repoId: string,
    snapshotId: string,
    signal?: AbortSignal,
  ) =>
    request<StructuralSummaryV1>(
      `/repositories/${repoId}/snapshots/${snapshotId}/structural-report`,
      { signal },
    ).then((value) => hydrateReport(repoId, value, signal)),
  createScan: (
    repoId: string,
    snapshotId: string,
    csrf: string,
    key?: string,
    config?: import("./generated/types.gen").ScanConfigV1,
  ) =>
    request<{
      spec_id: string;
      job_id: string;
      snapshot_id: string;
      status_url: string;
    }>(`/repositories/${repoId}/snapshots/${snapshotId}/scans`, {
      method: "POST",
      headers: mutationHeaders(csrf, key),
      body: JSON.stringify({ config: config ?? null }),
    }),
  scanSummary: (
    repoId: string,
    snapshotId: string,
    runId: string,
    signal?: AbortSignal,
  ) =>
    request<import("../features/findings/types").ScanSummaryResponseV1>(
      `/repositories/${repoId}/snapshots/${snapshotId}/scans/${runId}/summary`,
      { signal },
    ),
  findingsList: (
    repoId: string,
    snapshotId: string,
    runId: string,
    params: {
      category?: string;
      severity?: string;
      disposition?: string;
      triage_state?: string;
      cursor?: string;
      limit?: number;
    } = {},
    signal?: AbortSignal,
  ) => {
    const q = new URLSearchParams();
    if (params.category && params.category !== "all")
      q.set("category", params.category);
    if (params.severity && params.severity !== "all")
      q.set("severity", params.severity);
    if (params.disposition && params.disposition !== "all")
      q.set("disposition", params.disposition);
    if (params.triage_state && params.triage_state !== "all")
      q.set("triage_state", params.triage_state);
    if (params.cursor) q.set("cursor", params.cursor);
    if (params.limit) q.set("limit", String(params.limit));
    const qs = q.toString() ? `?${q.toString()}` : "";
    return request<import("../features/findings/types").FindingListResponseV1>(
      `/repositories/${repoId}/snapshots/${snapshotId}/scans/${runId}/findings${qs}`,
      { signal },
    );
  },
  findingDetail: (
    repoId: string,
    snapshotId: string,
    findingId: string,
    signal?: AbortSignal,
  ) =>
    request<import("../features/findings/types").FindingDetailResponseV1>(
      `/repositories/${repoId}/snapshots/${snapshotId}/findings/${findingId}`,
      { signal },
    ),
  triageFinding: (
    repoId: string,
    snapshotId: string,
    findingId: string,
    transition: import("../features/findings/types").TriageTransitionV1,
    csrf: string,
    key?: string,
  ) =>
    request<import("../features/findings/types").TriageRecordV1>(
      `/repositories/${repoId}/snapshots/${snapshotId}/findings/${findingId}/triage`,
      {
        method: "POST",
        headers: mutationHeaders(csrf, key),
        body: JSON.stringify(transition),
      },
    ),
  triageHistory: (
    repoId: string,
    snapshotId: string,
    findingId: string,
    signal?: AbortSignal,
    cursor?: string,
    limit: number = 50,
  ) => {
    const query = new URLSearchParams({ limit: String(limit) });
    if (cursor) query.set("cursor", cursor);
    return request<import("../features/findings/types").TriageHistoryV1>(
      `/repositories/${repoId}/snapshots/${snapshotId}/findings/${findingId}/triage/history?${query}`,
      { signal },
    );
  },
  featureTrace: (
    repoId: string,
    snapshotId: string,
    findingId: string,
    budget?: import("../features/findings/types").TraceBudgetV1,
    csrf?: string,
    key?: string,
  ) =>
    request<import("../features/findings/types").FeatureTraceV1>(
      `/repositories/${repoId}/snapshots/${snapshotId}/findings/${findingId}/trace`,
      {
        method: "POST",
        headers: mutationHeaders(csrf ?? "", key),
        body: JSON.stringify(budget ?? {}),
      },
    ),
  indexAvailability: (
    repoId: string,
    snapshotId: string,
    signal?: AbortSignal,
  ) =>
    request<import("./generated/types.gen").IndexAvailabilityV1>(
      `/repositories/${repoId}/snapshots/${snapshotId}/indexes`,
      { signal },
    ),
  createIndex: (
    repoId: string,
    snapshotId: string,
    csrf: string,
    key: string,
  ) =>
    request<import("./generated/types.gen").IndexCreateResponseV1>(
      `/repositories/${repoId}/snapshots/${snapshotId}/indexes`,
      {
        method: "POST",
        headers: mutationHeaders(csrf, key),
        body: JSON.stringify({ request_key: key }),
      },
    ),
  indexJob: (
    repoId: string,
    snapshotId: string,
    jobId: string,
    signal?: AbortSignal,
  ) =>
    request<import("./generated/types.gen").IndexStatusV1>(
      `/repositories/${repoId}/snapshots/${snapshotId}/index-jobs/${jobId}`,
      { signal },
    ),
  cancelIndex: (
    repoId: string,
    snapshotId: string,
    jobId: string,
    csrf: string,
  ) =>
    request<import("./generated/types.gen").IndexStatusV1>(
      `/repositories/${repoId}/snapshots/${snapshotId}/index-jobs/${jobId}/cancel`,
      {
        method: "POST",
        headers: mutationHeaders(csrf),
      },
    ),
  retryIndex: (
    repoId: string,
    snapshotId: string,
    jobId: string,
    csrf: string,
    key: string,
  ) =>
    request<import("./generated/types.gen").IndexRetryResponseV1>(
      `/repositories/${repoId}/snapshots/${snapshotId}/index-jobs/${jobId}/retry`,
      {
        method: "POST",
        headers: mutationHeaders(csrf, key),
        body: JSON.stringify({ request_key: key }),
      },
    ),
  searchExact: (
    repoId: string,
    snapshotId: string,
    query: string,
    limit: number = 20,
    csrf?: string,
    key?: string,
    signal?: AbortSignal,
  ) =>
    request<import("../features/retrieval/types").SearchResponseV1>(
      `/repositories/${repoId}/snapshots/${snapshotId}/search/exact`,
      {
        method: "POST",
        headers: mutationHeaders(csrf ?? "", key),
        body: JSON.stringify({ query, limit }),
        signal,
      },
    ),
  searchLexical: (
    repoId: string,
    snapshotId: string,
    query: string,
    limit: number = 20,
    csrf?: string,
    key?: string,
    signal?: AbortSignal,
  ) =>
    request<import("../features/retrieval/types").SearchResponseV1>(
      `/repositories/${repoId}/snapshots/${snapshotId}/search/lexical`,
      {
        method: "POST",
        headers: mutationHeaders(csrf ?? "", key),
        body: JSON.stringify({ query, limit }),
        signal,
      },
    ),
  searchDense: (
    repoId: string,
    snapshotId: string,
    query: string,
    indexId?: string,
    limit: number = 20,
    csrf?: string,
    key?: string,
    signal?: AbortSignal,
  ) =>
    request<import("../features/retrieval/types").DenseSearchResponseV1>(
      `/repositories/${repoId}/snapshots/${snapshotId}/search/dense`,
      {
        method: "POST",
        headers: mutationHeaders(csrf ?? "", key),
        body: JSON.stringify({ query, index_id: indexId, limit }),
        signal,
      },
    ),
  searchHybrid: (
    repoId: string,
    snapshotId: string,
    query: string,
    limit: number = 20,
    denseIndexId?: string,
    csrf?: string,
    key?: string,
    signal?: AbortSignal,
  ) =>
    request<import("../features/retrieval/types").HybridSearchResponseV1>(
      `/repositories/${repoId}/snapshots/${snapshotId}/search/hybrid`,
      {
        method: "POST",
        headers: mutationHeaders(csrf ?? "", key),
        body: JSON.stringify({
          query,
          limit,
          dense_index_id: denseIndexId,
        }),
        signal,
      },
    ),
  assembleContext: (
    repoId: string,
    snapshotId: string,
    body: import("../features/retrieval/types").ContextAssemblyRequestV1,
    csrf?: string,
    key?: string,
    signal?: AbortSignal,
  ) =>
    request<import("../features/retrieval/types").ContextPacketV1>(
      `/repositories/${repoId}/snapshots/${snapshotId}/context/assemble`,
      {
        method: "POST",
        headers: mutationHeaders(csrf ?? "", key),
        body: JSON.stringify(body),
        signal,
      },
    ),
  recordMemory: (
    repoId: string,
    snapshotId: string,
    body: import("../features/retrieval/types").MemoryCreateRequestV1,
    csrf: string,
    key?: string,
  ) =>
    request<import("../features/retrieval/types").MemoryEntryV1>(
      `/repositories/${repoId}/snapshots/${snapshotId}/memories`,
      {
        method: "POST",
        headers: mutationHeaders(csrf, key),
        body: JSON.stringify(body),
      },
    ),
  previewContext: (
    repoId: string,
    snapshotId: string,
    body: import("./generated/types.gen").ContextPreviewRequestV1,
    csrf: string,
  ) =>
    request<import("./generated/types.gen").ContextPreviewV1>(
      `/repositories/${repoId}/snapshots/${snapshotId}/context/preview`,
      {
        method: "POST",
        headers: mutationHeaders(csrf),
        body: JSON.stringify(body),
      },
    ),
  memoryReviewPage: (
    repoId: string,
    snapshotId: string,
    cursor?: string,
    signal?: AbortSignal,
  ) => {
    const params = new URLSearchParams({ snapshot_id: snapshotId });
    if (cursor) params.set("cursor", cursor);
    return request<import("./generated/types.gen").MemoryManagementPageV1>(
      `/repositories/${repoId}/memory-review?${params}`,
      { signal },
    );
  },
  memoryHistory: (repoId: string, memoryId: string, signal?: AbortSignal) =>
    request<import("./generated/types.gen").MemoryHistoryV1>(
      `/repositories/${repoId}/memories/${memoryId}/history`,
      { signal },
    ),
  reviewMemory: (
    repoId: string,
    memoryId: string,
    body: import("./generated/types.gen").MemoryReviewRequestV1,
    csrf: string,
  ) =>
    request<import("./generated/types.gen").MemoryEntryV1>(
      `/repositories/${repoId}/memories/${memoryId}/reviews`,
      {
        method: "POST",
        headers: mutationHeaders(csrf, body.request_key),
        body: JSON.stringify(body),
      },
    ),
  queryMemories: (
    repoId: string,
    snapshotId: string,
    params: {
      query?: string;
      memory_kind?: string;
      topic?: string;
      history_mode?: "off" | "current_only" | "historical_hints";
    } = {},
    signal?: AbortSignal,
  ) => {
    const q = new URLSearchParams();
    if (params.query) q.set("query", params.query);
    if (params.memory_kind) q.set("memory_kind", params.memory_kind);
    if (params.topic) q.set("topic", params.topic);
    if (params.history_mode) q.set("history_mode", params.history_mode);
    const qs = q.toString() ? `?${q.toString()}` : "";
    return request<import("../features/retrieval/types").MemoryQueryResponseV1>(
      `/repositories/${repoId}/snapshots/${snapshotId}/memories${qs}`,
      { signal },
    );
  },
  astFileFacts: (
    repoId: string,
    snapshotId: string,
    fileId: string,
    signal?: AbortSignal,
  ) =>
    request<FileFactsV1>(
      `/repositories/${repoId}/snapshots/${snapshotId}/ast-facts/files/${fileId}`,
      { signal },
    ),
  sourceView: (
    repoId: string,
    snapshotId: string,
    fileId: string,
    params: {
      /** Ignored by the server, which reads byte ranges; kept so existing callers compile. */
      start_line?: number;
      end_line?: number;
      start_byte?: number;
      end_byte?: number;
      representation?: string;
    } = {},
    signal?: AbortSignal,
  ) => {
    const q = new URLSearchParams();
    if (params.start_line) q.set("start_line", String(params.start_line));
    if (params.end_line) q.set("end_line", String(params.end_line));
    if (params.start_byte !== undefined && params.end_byte !== undefined) {
      q.set("start_byte", String(params.start_byte));
      q.set("end_byte", String(params.end_byte));
    }
    if (params.representation) q.set("representation", params.representation);
    const qs = q.toString() ? `?${q.toString()}` : "";
    return request<import("../features/retrieval/types").SourceViewResultV1>(
      `/repositories/${repoId}/snapshots/${snapshotId}/files/${fileId}/source-view${qs}`,
      { signal },
    );
  },
  createInvestigation: (
    repoId: string,
    req:
      | import("../features/investigations/types").InvestigationCreateRequestV2
      | import("../features/investigations/types").InvestigationCreateRequestV1,
    csrf: string,
    key?: string,
  ) =>
    request<
      | import("../features/investigations/types").InvestigationSummaryV2
      | import("../features/investigations/types").InvestigationSummaryV1
    >(`/repositories/${repoId}/investigations`, {
      method: "POST",
      headers: mutationHeaders(csrf, key),
      body: JSON.stringify(req),
    }),
  listInvestigations: (
    repoId: string,
    findingId?: string,
    signal?: AbortSignal,
    cursor?: string,
  ) => {
    const params = new URLSearchParams();
    if (findingId) params.set("finding_id", findingId);
    if (cursor) params.set("cursor", cursor);
    const qs = params.size ? `?${params}` : "";
    return request<
      | import("../features/investigations/types").InvestigationListResponseV2
      | import("../features/investigations/types").InvestigationListResponseV1
    >(`/repositories/${repoId}/investigations${qs}`, { signal });
  },
  getInvestigation: (
    repoId: string,
    investigationId: string,
    signal?: AbortSignal,
  ) =>
    request<
      | import("../features/investigations/types").InvestigationDetailResponseV2
      | import("../features/investigations/types").InvestigationDetailResponseV1
    >(`/repositories/${repoId}/investigations/${investigationId}`, { signal }),
  executeInvestigation: (
    repoId: string,
    investigationId: string,
    csrf: string,
    key?: string,
  ) =>
    request<
      | import("../features/investigations/types").InvestigationStartResponseV1
      | import("../features/investigations/types").InvestigationDetailResponseV1
    >(`/repositories/${repoId}/investigations/${investigationId}/execute`, {
      method: "POST",
      headers: mutationHeaders(csrf, key),
    }),
  cancelInvestigation: (
    repoId: string,
    investigationId: string,
    csrf: string,
    key?: string,
  ) =>
    request<
      import("../features/investigations/types").InvestigationCancelResponseV1
    >(`/repositories/${repoId}/investigations/${investigationId}/cancel`, {
      method: "POST",
      headers: mutationHeaders(csrf, key),
    }),
  resumeInvestigation: (
    repoId: string,
    investigationId: string,
    req: import("../features/investigations/types").InvestigationResumeRequestV1,
    csrf: string,
    key?: string,
  ) =>
    request<
      import("../features/investigations/types").InvestigationStartResponseV1
    >(`/repositories/${repoId}/investigations/${investigationId}/resume`, {
      method: "POST",
      headers: mutationHeaders(csrf, key),
      body: JSON.stringify(req),
    }),
  retryInvestigation: (
    repoId: string,
    investigationId: string,
    req: import("../features/investigations/types").InvestigationRetryRequestV1,
    csrf: string,
    key?: string,
  ) =>
    request<import("../features/investigations/types").InvestigationSummaryV2>(
      `/repositories/${repoId}/investigations/${investigationId}/retry`,
      {
        method: "POST",
        headers: mutationHeaders(csrf, key),
        body: JSON.stringify(req),
      },
    ),
  listInvestigationEvents: (
    repoId: string,
    investigationId: string,
    afterSequence?: number,
    signal?: AbortSignal,
  ) => {
    const qs =
      afterSequence !== undefined ? `?after_sequence=${afterSequence}` : "";
    return request<
      | import("../features/investigations/types").InvestigationEventPageV1
      | import("../features/investigations/types").InvestigationEvent[]
    >(`/repositories/${repoId}/investigations/${investigationId}/events${qs}`, {
      signal,
    });
  },
  submitInvestigationFeedback: (
    repoId: string,
    investigationId: string,
    feedback: import("../features/investigations/types").InvestigationFeedbackRequestV1,
    csrf: string,
    key?: string,
  ) =>
    request<{
      status: string;
      feedback_type: string;
      memory_entry_id?: string | null;
    }>(`/repositories/${repoId}/investigations/${investigationId}/feedback`, {
      method: "POST",
      headers: mutationHeaders(csrf, key),
      body: JSON.stringify(feedback),
    }),
};
export function mutationHeaders(
  csrf: string,
  key: string = crypto.randomUUID(),
): Record<string, string> {
  return {
    "X-CSRF-Token": csrf,
    "Idempotency-Key": key,
    "Content-Type": "application/json",
  };
}

async function hydrateReport(
  repoId: string,
  value: StructuralSummaryV1,
  signal?: AbortSignal,
): Promise<ArchitectureReportV1> {
  const report = { ...value } as ArchitectureReportV1;
  // Every response and collection has a server-enforced cap. Fetch only a user-selected report.
  for (const section of [
    "symbols",
    "resolutions",
    "routes",
    "requests",
    "links",
    "diagnostics",
    "components",
    "symbol_map",
    "evidence_map",
    "excerpts",
  ] as const) {
    const items: unknown[] = [];
    let after: string | null = null;
    do {
      const page: StructuralSectionPageV1 = await request(
        `/repositories/${repoId}/analyses/${value.run_ref.run_id}/report/${section}?limit=100${after ? `&after=${encodeURIComponent(after)}` : ""}`,
        { signal },
      );
      items.push(...page.items);
      after = page.next_cursor ?? null;
      if (items.length > 10000) throw new Error("Report capacity exceeded");
    } while (after);
    Object.assign(report, { [section]: items });
  }
  return report;
}
