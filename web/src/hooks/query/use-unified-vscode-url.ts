import { useQuery } from "@tanstack/react-query";
import type { VSCodeStatusResponse } from "@nexus/client";
import { useTranslation } from "react-i18next";
import { useConversationId } from "#/hooks/use-conversation-id";
import { I18nKey } from "#/i18n/declaration";
import ConversationService from "#/api/conversation-service/conversation-service.api";
import AgentServerConversationService from "#/api/conversation-service/agent-server-conversation-service.api";
import { transformVSCodeUrl } from "#/utils/vscode-url-helper";
import { useRuntimeIsReady } from "#/hooks/use-runtime-is-ready";
import { useActiveConversation } from "#/hooks/query/use-active-conversation";
import {
  getOriginVSCodeBasePath,
  isVSCodeUrlServedByOrigin,
} from "#/utils/vscode-origin";

interface VSCodeUrlResult {
  url: string | null;
}

export const useUnifiedVSCodeUrl = () => {
  const { t } = useTranslation("nexus");
  const { conversationId } = useConversationId();
  const runtimeIsReady = useRuntimeIsReady({ allowAgentError: true });
  const { data: conversation } = useActiveConversation();

  const conversationUrl = conversation?.conversation_url ?? null;
  const sessionApiKey = conversation?.session_api_key ?? null;

  // The origin half of the availability question. The agent-server will
  // happily report an editor this page has no route to — see
  // `#/utils/vscode-origin`. `null` means this origin serves no editor, in
  // which case there is nothing to probe for and nothing to render.
  const originBasePath = getOriginVSCodeBasePath();
  const originServesEditor = originBasePath !== null;

  // Capability probe. `/api/vscode/status` answers 200 with
  // `enabled: false` when the deployment set `enable_vscode: false`, so a
  // deliberately editor-less deployment is a value here rather than an
  // error — unlike `/api/vscode/url`, which answers 503 and is therefore
  // indistinguishable from an auth, proxy, or server failure.
  const statusQuery = useQuery<VSCodeStatusResponse>({
    queryKey: [
      "unified",
      "vscode_status",
      "local",
      conversationId,
      conversationUrl,
      sessionApiKey,
    ],
    queryFn: () =>
      AgentServerConversationService.getVSCodeStatus(
        conversationUrl,
        sessionApiKey,
      ),
    enabled: originServesEditor && runtimeIsReady && !!conversationId,
    refetchOnMount: true,
  });

  // `enabled: false` is the deployment switch. `running: false` alongside
  // `enabled: true` means the process failed to start or has died.
  const editorIsAvailable =
    statusQuery.data?.enabled === true && statusQuery.data?.running === true;

  const localQuery = useQuery<VSCodeUrlResult>({
    queryKey: [
      "unified",
      "vscode_url",
      "local",
      conversationId,
      conversationUrl,
      sessionApiKey,
    ],
    queryFn: async () => {
      if (!conversationId) throw new Error("No conversation ID");

      const response = await AgentServerConversationService.getVSCodeUrl(
        conversationId,
        conversationUrl,
        sessionApiKey,
      ).catch(() => ConversationService.getVSCodeUrl(conversationId));

      return { url: transformVSCodeUrl(response.vscode_url) };
    },
    enabled:
      originServesEditor &&
      runtimeIsReady &&
      !!conversationId &&
      editorIsAvailable,
    refetchOnMount: true,
    retry: 3,
  });

  const { data } = localQuery;
  // The URL request only starts once the capability probe has cleared it,
  // so the control is "loading" for the probe as well.
  const isLoading = statusQuery.isLoading || localQuery.isLoading;
  const isError = statusQuery.isError || localQuery.isError;
  const { isSuccess, status } = localQuery;
  const error = statusQuery.error ?? localQuery.error;
  const refetch = async (): Promise<{ data: VSCodeUrlResult | undefined }> => {
    // An observer's own `refetch()` does not consult `enabled`, so a click
    // after a failed probe still retries rather than silently doing nothing.
    const result = await localQuery.refetch();
    return { data: result.data };
  };
  // Hide only on an explicit, terminal capability answer: this origin serves
  // no editor, the probe reports no usable editor, the editor reports no URL,
  // or the URL resolves somewhere this origin does not route the editor.
  // A failed probe is deliberately not "unavailable".
  const isUnavailable =
    !originServesEditor ||
    (statusQuery.isSuccess && !editorIsAvailable) ||
    (isSuccess && !localQuery.data?.url) ||
    (isSuccess &&
      !isVSCodeUrlServedByOrigin(localQuery.data?.url, originBasePath));

  // Derive the i18n'd "URL unavailable" message outside `queryFn` so the
  // queryKey doesn't have to include `t`.
  const errorMessage =
    data && !data.url ? t(I18nKey.VSCODE$URL_NOT_AVAILABLE) : null;

  return {
    data: data ? { ...data, error: errorMessage } : undefined,
    error,
    isLoading,
    isError,
    isSuccess,
    isUnavailable,
    status,
    refetch,
  };
};
