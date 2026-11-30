import { api, mutationHeaders, request } from "../../api/client";
import type { SubmissionRecordV1 } from "../../api/generated/types.gen";
import { startAgentSession } from "../../features/agent/commands";
import type { IntakeApi } from "./openFolder";

/** The existing upload, admission and session routes, with the signed-in session's CSRF token. */
export function realIntakeApi(csrf: () => Promise<string>): IntakeApi & {
  importGitHub(url: string): Promise<{ id: string; repository_id: string }>;
} {
  return {
    async importGitHub(url) {
      return api.importGitHubUrl(url, await csrf(), crypto.randomUUID());
    },
    async createRepository(name, key) {
      const token = await csrf();
      return api.createRepository(
        {
          repository_key: key,
          display_name: name.slice(0, 200),
          source_kind: "archive",
        },
        token,
        crypto.randomUUID(),
      );
    },
    async reserveUpload(repositoryId, filename, size) {
      return request<SubmissionRecordV1>(
        `/repositories/${repositoryId}/uploads`,
        {
          method: "POST",
          headers: mutationHeaders(await csrf()),
          body: JSON.stringify({
            repository_id: repositoryId,
            filename,
            declared_size: size,
          }),
        },
      );
    },
    async putContent(submissionId, zip, signal) {
      await request<SubmissionRecordV1>(
        `/submissions/${submissionId}/content`,
        {
          method: "PUT",
          headers: {
            "Content-Type": "application/zip",
            "X-CSRF-Token": await csrf(),
          },
          body: zip,
          signal,
        },
      );
    },
    submission: (submissionId) => api.submission(submissionId),
    async cancelSubmission(submissionId) {
      await request<SubmissionRecordV1>(`/submissions/${submissionId}`, {
        method: "DELETE",
        headers: { "X-CSRF-Token": await csrf() },
      });
    },
    async createSession(repositoryId, snapshotId) {
      return startAgentSession(await csrf(), repositoryId, snapshotId);
    },
  };
}
