import { isAxiosError } from "axios";
import { RemoteWorkspace } from "@nexus/client/workspace/remote-workspace";
import { mapAnyGitStatusToClientStatus } from "#/utils/git-status-mapper";
import type { GitChange, GitChangeDiff, GitCommitsPage } from "../nexus.types";
import { getAgentServerClientOptions } from "../agent-server-client-options";
import { isSdkHttpStatusError } from "../agent-server-compatibility";

interface AgentServerGitChange {
  status: string;
  path: string;
}

interface AgentServerGitCommit {
  sha: string;
  short_sha: string;
  subject: string;
  author: string;
  timestamp: string;
}

interface AgentServerGitCommitsPage {
  commits: AgentServerGitCommit[];
  has_more: boolean;
}

/**
 * Git operations for agent-server conversations. The runtime is reachable
 * directly from the browser, so the SDK's `RemoteWorkspace` calls land on it,
 * authenticated with the conversation's `X-Session-API-Key`.
 */

/**
 * The runtime's `/api/git/{changes,diff}` endpoints prepend
 * `/workspace/` to relative paths (so a relative arg like
 * `workspace/project` becomes `/workspace/workspace/project` and 404s).
 * `getGitPath` returns the local agent-server's relative convention by
 * default; normalize to an absolute path before sending to the runtime.
 */
function toAbsoluteRuntimePath(path: string): string {
  return path.startsWith("/") ? path : `/${path}`;
}

/**
 * GET an arbitrary runtime git endpoint. Targets the
 * per-conversation runtime host directly via the SDK's public `HttpClient`
 * (the typed `gitChanges`/`gitDiff` wrappers don't know the newer
 * endpoints/params, and they re-wrap errors, dropping the `.status` needed
 * for 404 feature-detection). Authenticated with the sandbox's session API
 * key.
 */
async function getFromRuntime<T>(
  conversationUrl: string | null | undefined,
  sessionApiKey: string | null | undefined,
  apiPath: string,
  params: { path: string } & Record<string, string>,
  managedId?: string,
): Promise<T> {
  const response = await new RemoteWorkspace({
    ...getAgentServerClientOptions({
      conversationUrl,
      sessionApiKey,
      conversationId: managedId,
    }),
    ...(managedId ? { scopedRoutes: true } : {}),
  }).client.get<T>(apiPath, {
    params: { ...params, path: toAbsoluteRuntimePath(params.path) },
  });
  return response.data;
}

/**
 * The commit endpoints are newer than some deployed agent servers. A 404
 * (route absent) means "server too old" — callers hide the commits section
 * instead of surfacing an error. Calls through the shared TypeScript client throw the SDK's `HttpError`; the axios
 * check is kept as a safety net for axios-shaped errors.
 */
function isEndpointMissingError(error: unknown): boolean {
  return (
    isSdkHttpStatusError(error, 404) ||
    (isAxiosError(error) && error.response?.status === 404)
  );
}

class AgentServerGitService {
  static async getGitChanges(
    conversationId: string,
    conversationUrl: string | null | undefined,
    sessionApiKey: string | null | undefined,
    path: string,
    managed = false,
  ): Promise<GitChange[]> {
    // No `ref`: let the server auto-detect the base (origin branch /
    // merge-base), so changes the agent has already committed still show
    // up. `ref: "HEAD"` would go blank after every `git commit`.
    const changes = await new RemoteWorkspace({
      ...getAgentServerClientOptions({
        conversationId,
        conversationUrl,
        sessionApiKey,
      }),
      ...(managed ? { scopedRoutes: true } : {}),
    }).gitChanges(path);

    if (!Array.isArray(changes)) {
      throw new Error(
        "Invalid response from runtime - runtime may be unavailable",
      );
    }

    return changes.map((change) => ({
      status: mapAnyGitStatusToClientStatus(
        String(change.status) as Parameters<
          typeof mapAnyGitStatusToClientStatus
        >[0],
      ),
      path: change.path,
    }));
  }

  /**
   * List the conversation's commits (display-base..HEAD, newest first).
   * Resolves to `null` when the agent server predates the endpoint (404),
   * so callers can hide the commits section instead of erroring.
   */
  static async getGitCommits(
    conversationUrl: string | null | undefined,
    sessionApiKey: string | null | undefined,
    path: string,
    limit = 50,
    managedId?: string,
  ): Promise<GitCommitsPage | null> {
    try {
      const page = await getFromRuntime<AgentServerGitCommitsPage>(
        conversationUrl,
        sessionApiKey,
        "/api/git/commits",
        { path, limit: String(limit) },
        managedId,
      );
      return {
        commits: (page?.commits ?? []).map((commit) => ({
          sha: commit.sha,
          shortSha: commit.short_sha,
          subject: commit.subject,
          author: commit.author,
          timestamp: commit.timestamp,
        })),
        hasMore: Boolean(page?.has_more),
      };
    } catch (error) {
      if (isEndpointMissingError(error)) return null;
      throw error;
    }
  }

  /** Files changed by a single commit (vs its first parent). */
  static async getCommitChanges(
    conversationUrl: string | null | undefined,
    sessionApiKey: string | null | undefined,
    path: string,
    sha: string,
    managedId?: string,
  ): Promise<GitChange[]> {
    const changes = await getFromRuntime<AgentServerGitChange[]>(
      conversationUrl,
      sessionApiKey,
      `/api/git/commits/${encodeURIComponent(sha)}/changes`,
      { path },
      managedId,
    );

    if (!Array.isArray(changes)) {
      throw new Error(
        "Invalid response from runtime - runtime may be unavailable",
      );
    }

    return changes.map((change) => ({
      status: mapAnyGitStatusToClientStatus(
        String(change.status) as Parameters<
          typeof mapAnyGitStatusToClientStatus
        >[0],
      ),
      path: change.path,
    }));
  }

  static async getGitChangeDiff(
    conversationId: string,
    conversationUrl: string | null | undefined,
    sessionApiKey: string | null | undefined,
    path: string,
    commit?: string,
    managed = false,
  ): Promise<GitChangeDiff> {
    if (commit) {
      // Per-commit diff: both sides come from git objects on the server,
      // so files the commit deleted still render.
      const commitDiff = await getFromRuntime<
        GitChangeDiff & { diff?: string }
      >(
        conversationUrl,
        sessionApiKey,
        "/api/git/diff",
        { path, commit },
        managed ? conversationId : undefined,
      );
      return {
        modified: commitDiff?.modified ?? "",
        original: commitDiff?.original ?? "",
        ...(commitDiff?.diff ? { diff: commitDiff.diff } : {}),
      } as GitChangeDiff;
    }

    // No `ref` for the same reason as getGitChanges: the base must match
    // the one the change list was computed against.
    const diff = (await new RemoteWorkspace({
      ...getAgentServerClientOptions({
        conversationId,
        conversationUrl,
        sessionApiKey,
      }),
      ...(managed ? { scopedRoutes: true } : {}),
    }).gitDiff(path)) as GitChangeDiff & { diff?: string };

    return {
      modified: diff.modified ?? "",
      original: diff.original ?? "",
      ...(diff.diff ? { diff: diff.diff } : {}),
    } as GitChangeDiff;
  }
}

export default AgentServerGitService;
