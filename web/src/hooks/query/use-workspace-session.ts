import { RemoteWorkspace } from "@nexus/client/workspace/remote-workspace";
import { useQuery } from "@tanstack/react-query";

import { getAgentServerClientOptions } from "#/api/agent-server-client-options";
import { useActiveConversation } from "#/hooks/query/use-active-conversation";
import { useRuntimeIsReady } from "#/hooks/use-runtime-is-ready";

export interface WorkspaceSession {
  /**
   * Absolute URL prefix for the conversation's static workspace fileserver,
   * always ending in a `/`. Append a relative path to address a single file
   * (e.g. `${baseUrl}index.html`).
   */
  baseUrl: string;
}

/**
 * Mint a workspace static-asset session for the active conversation.
 *
 * Calling `POST /api/auth/workspace-session` exchanges the conversation's
 * `X-Session-API-Key` for an `workspace_session_key` cookie scoped to
 * `/api/conversations`. Once that cookie is set the browser can embed
 * workspace artifacts directly as `<iframe src>` / `<img src>` / top-level
 * navigations — which it cannot do when the only credential is a custom
 * request header.
 *
 * The query stays disabled (and `data` is `null`) until the runtime is ready
 * and the active backend is local.
 *
 * We treat the call as cache-once-per-conversation: the cookie lives in
 * the browser jar, so re-issuing the POST on every component remount is
 * wasted work. `staleTime: Infinity` keeps the cached `baseUrl` in place
 * for the lifetime of the conversation; only switching conversations (a
 * different `conversationId` in the query key) re-runs it.
 *
 * Returns `null` from `data` until the session has been minted, so
 * callers can gate iframe / img rendering on a definite "the cookie is
 * set" signal rather than guessing.
 */
export function useWorkspaceSession(): {
  data: WorkspaceSession | null;
  isLoading: boolean;
  isError: boolean;
  error: Error | null;
} {
  const { data: conversation } = useActiveConversation();
  const agentRuntimeIsReady = useRuntimeIsReady({ allowAgentError: true });
  const runtimeIsReady = conversation?.runtime_managed
    ? conversation.sandbox_status === "RUNNING"
    : agentRuntimeIsReady;

  const conversationId = conversation?.id;
  const conversationUrl = conversation?.conversation_url;
  const sessionApiKey = conversation?.session_api_key;
  const enabled = runtimeIsReady && !!conversationId;

  const query = useQuery<WorkspaceSession>({
    queryKey: [
      "workspace-session",
      conversationId,
      conversationUrl,
      sessionApiKey,
      conversation?.runtime_managed,
    ],
    queryFn: async () => {
      if (conversation?.runtime_managed) {
        const { host } = getAgentServerClientOptions({ conversationUrl });
        return {
          baseUrl:
            host +
            "/api/conversations/" +
            encodeURIComponent(conversationId!) +
            "/workspace/",
        };
      }
      const workspace = new RemoteWorkspace(
        getAgentServerClientOptions({
          conversationUrl,
          sessionApiKey,
        }),
      );
      const baseUrl = await workspace.startWorkspaceSession(conversationId!);
      return { baseUrl };
    },
    enabled,
    // The cookie is sticky; minting it once per page-load is plenty.
    staleTime: Infinity,
    gcTime: Infinity,
    // No auto-retry: a 401 here means the session API key isn't valid for
    // this conversation, which won't fix itself on a second POST. The
    // user can re-trigger by reloading or switching conversation.
    retry: false,
  });

  return {
    data: query.data ?? null,
    isLoading: query.isLoading,
    isError: query.isError,
    error: (query.error as Error | null) ?? null,
  };
}

/**
 * Append a workspace-relative path to a base URL produced by
 * {@link useWorkspaceSession}, URL-encoding each segment but preserving
 * `/` separators. Pass an empty / undefined `relativePath` to get the
 * directory base back (server then falls back to its `index.html`).
 */
export function joinWorkspaceUrl(
  baseUrl: string,
  relativePath?: string | null,
): string {
  const cleaned = (relativePath ?? "").replace(/^\/+/, "");
  if (!cleaned) return baseUrl;
  if (
    cleaned
      .split("/")
      .some(
        (part) => !part || part === "." || part === ".." || part.includes("\\"),
      )
  ) {
    throw new Error("Invalid workspace path");
  }
  const encoded = cleaned
    .split("/")
    .map((segment) => encodeURIComponent(segment))
    .join("/");
  // baseUrl is guaranteed to end with a single trailing slash by the
  // server's contract (startWorkspaceSession returns `${host}/api/.../workspace/`).
  return `${baseUrl}${encoded}`;
}
