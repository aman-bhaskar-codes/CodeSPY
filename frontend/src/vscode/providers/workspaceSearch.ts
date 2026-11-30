import type { CancellationToken } from "@codingame/monaco-vscode-api/vscode/vs/base/common/cancellation";
import { URI } from "@codingame/monaco-vscode-api/vscode/vs/base/common/uri";
import {
  SearchCompletionExitCode,
  TextSearchMatch,
  type IFileMatch,
  type IFileQuery,
  type ISearchComplete,
  type ISearchProgressItem,
  type ISearchResultProvider,
  type ITextQuery,
} from "@codingame/monaco-vscode-api/vscode/vs/workbench/services/search/common/search";
import type { FsApi } from "./fsApi";
import { fuzzyPath, globList, matchRanges } from "./searchMatch";

const DEFAULT_LIMIT = 500;

function abortOn(token: CancellationToken | undefined): AbortController {
  const controller = new AbortController();
  token?.onCancellationRequested(() => controller.abort());
  return controller;
}

/**
 * Search in a session's workspace for VS Code's Search view and Quick Open (plan section 13, items 1 and 2).
 * Text search is the sandbox's grep through `fs/search`; the server returns matching lines and this works out the
 * highlighted ranges. File search lists the workspace's paths once per call and applies VS Code's loose name match,
 * and VS Code ranks the result itself.
 */
export class WorkspaceSearchProvider implements ISearchResultProvider {
  constructor(
    private readonly scheme: string,
    private readonly api: FsApi,
  ) {}

  async getAIName(): Promise<string | undefined> {
    return undefined;
  }

  async clearCache(): Promise<void> {}

  private resource(path: string): URI {
    return URI.from({ scheme: this.scheme, path: `/${path}` });
  }

  async textSearch(
    query: ITextQuery,
    onProgress?: (p: ISearchProgressItem) => void,
    token?: CancellationToken,
  ): Promise<ISearchComplete> {
    const info = query.contentPattern;
    const limit = query.maxResults ?? DEFAULT_LIMIT;
    let found;
    try {
      found = await this.api.search(
        info.pattern,
        {
          regex: Boolean(info.isRegExp),
          case: Boolean(info.isCaseSensitive),
          word: Boolean(info.isWordMatch),
          include: globList(query.includePattern as Record<string, unknown>),
          exclude: globList(query.excludePattern as Record<string, unknown>),
          limit,
        },
        abortOn(token).signal,
      );
    } catch {
      return {
        results: [],
        messages: [
          {
            type: 2,
            text: "The search could not be completed. Check the pattern and try again.",
          },
        ],
      } as unknown as ISearchComplete;
    }
    const byPath = new Map<string, IFileMatch>();
    for (const m of found.matches) {
      let file = byPath.get(m.path);
      if (!file) {
        file = { resource: this.resource(m.path), results: [] };
        byPath.set(m.path, file);
      }
      const ranges = matchRanges(m.text, info).map((r) => ({
        startLineNumber: m.line,
        startColumn: r.startColumn,
        endLineNumber: m.line,
        endColumn: r.endColumn,
      }));
      file.results!.push(
        new TextSearchMatch(m.text, ranges, query.previewOptions),
      );
    }
    const results = [...byPath.values()];
    for (const file of results) onProgress?.(file);
    return {
      results,
      limitHit: found.truncated,
      messages: [],
      exit: SearchCompletionExitCode.Normal,
    } as ISearchComplete;
  }

  async fileSearch(
    query: IFileQuery,
    token?: CancellationToken,
  ): Promise<ISearchComplete> {
    const listed = await this.api.files(abortOn(token).signal);
    const limit = query.maxResults ?? DEFAULT_LIMIT;
    const wanted = query.filePattern ?? "";
    const results: IFileMatch[] = [];
    let limitHit = listed.truncated;
    for (const path of listed.paths) {
      if (!fuzzyPath(path, wanted)) continue;
      if (results.length >= limit) {
        limitHit = true;
        break;
      }
      results.push({ resource: this.resource(path) });
    }
    return {
      results,
      limitHit,
      messages: [],
      exit: SearchCompletionExitCode.Normal,
    } as ISearchComplete;
  }
}
