import { useCallback, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import NexusConversationService from "#/api/nexus-conversation/nexus-conversation.api";
import { getAgentServerBaseUrl } from "#/api/agent-server-config";
import { isSdkHttpError } from "#/utils/sdk-http-error";
import { useNavigation } from "#/context/navigation-context";
import { useConversationProjectFilter } from "#/stores/conversation-project-filter-store";
import { getActiveBackend } from "#/api/backend-registry/active-store";
import { I18nKey } from "#/i18n/declaration";
import { getApiErrorMessage } from "#/utils/api-error-message";
import { displayErrorToast } from "#/utils/custom-toast-handlers";

/** Open an existing unsent conversation or go to the composer without allocating one. */
export function useOpenNewChat() {
  const { navigate, currentPath, getCurrentPath } = useNavigation();
  const { t } = useTranslation("nexus");
  const checking = useRef(false);
  const [pending, setPending] = useState(false);
  const open = useCallback(
    async (project?: number | null) => {
      if (checking.current) return;
      checking.current = true;
      setPending(true);
      const originalProject = useConversationProjectFilter.getState().projectId;
      const projectId = project === undefined ? originalProject : project;
      const backend = getActiveBackend().backend;
      const path = getCurrentPath?.() ?? currentPath;
      const stillHere = () =>
        getActiveBackend().backend === backend &&
        (getCurrentPath?.() ?? currentPath) === path &&
        useConversationProjectFilter.getState().projectId === originalProject;
      const platformHost = getAgentServerBaseUrl()?.replace(/\/+$/, "");
      const discoversDrafts =
        backend.authMode === "cookie" ||
        (backend.authMode !== "api-key" &&
          (!backend.host || backend.host.replace(/\/+$/, "") === platformHost));
      try {
        let id: string | null = null;
        if (discoversDrafts) {
          try {
            ({ id } = await NexusConversationService.findDraft(projectId));
          } catch (error) {
            // An older/direct server can interpret "draft" as an invalid UUID.
            if (
              !isSdkHttpError(error) ||
              ![404, 405, 422, 501].includes(error.status)
            )
              throw error;
          }
        }
        if (!stillHere()) return;
        if (project !== undefined)
          useConversationProjectFilter.getState().select(projectId);
        navigate(id ? `/conversations/${id}` : "/conversations");
      } catch (error) {
        if (stillHere())
          displayErrorToast(
            getApiErrorMessage(error, t(I18nKey.ERROR$GENERIC)),
          );
      } finally {
        checking.current = false;
        setPending(false);
      }
    },
    [currentPath, getCurrentPath, navigate, t],
  );
  return { open, pending };
}
