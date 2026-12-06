import { useMutation, useQueryClient } from "@tanstack/react-query";
import { uploadFilesToConversation } from "#/api/conversation-file-upload.api";
import { useActiveConversation } from "#/hooks/query/use-active-conversation";
import { FileUploadSuccessResponse } from "#/api/nexus.types";

interface UnifiedUploadFilesVariables {
  conversationId: string;
  files: File[];
}

/**
 * Uploads files for the active conversation (local agent-server or cloud runtime).
 */
export const useUnifiedUploadFiles = () => {
  const { data: conversation } = useActiveConversation();
  const queryClient = useQueryClient();

  return useMutation({
    mutationKey: ["unified-upload-files"],
    mutationFn: async (
      variables: UnifiedUploadFilesVariables,
    ): Promise<FileUploadSuccessResponse> => {
      const { conversationId, files } = variables;
      return uploadFilesToConversation(conversationId, files, conversation);
    },
    onSuccess: ({ uploaded_files }, { conversationId }) => {
      if (uploaded_files.length > 0) {
        void queryClient.invalidateQueries({
          queryKey: ["workspace-files", conversationId],
        });
        void queryClient.invalidateQueries({
          queryKey: ["workspace-file-content", conversationId],
        });
      }
    },
    meta: {
      disableToast: true,
    },
  });
};
