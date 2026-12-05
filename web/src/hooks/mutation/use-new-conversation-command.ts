import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import toast from "react-hot-toast";
import { I18nKey } from "#/i18n/declaration";
import {
  displayErrorToast,
  displaySuccessToast,
  TOAST_OPTIONS,
} from "#/utils/custom-toast-handlers";
import { useNavigation } from "#/context/navigation-context";
import NexusConversationService, {
  getPreferredAgent,
} from "#/api/nexus-conversation/nexus-conversation.api";

/** The /new command: a fresh conversation with the agent used last. */
export const useNewConversationCommand = () => {
  const queryClient = useQueryClient();
  const { navigate } = useNavigation();
  const { t } = useTranslation("nexus");

  return useMutation({
    mutationFn: () =>
      NexusConversationService.create({ agent: getPreferredAgent() }),
    onMutate: () => {
      toast.loading(t(I18nKey.CONVERSATION$CLEARING), {
        ...TOAST_OPTIONS,
        id: "clear-conversation",
      });
    },
    onSuccess: (created) => {
      toast.dismiss("clear-conversation");
      displaySuccessToast(t(I18nKey.CONVERSATION$CLEAR_SUCCESS));
      navigate(`/conversations/${created.id}`);
      queryClient.invalidateQueries({ queryKey: ["user", "conversations"] });
    },
    onError: (error) => {
      toast.dismiss("clear-conversation");
      const message =
        error instanceof Error
          ? error.message
          : t(I18nKey.CONVERSATION$CLEAR_UNKNOWN_ERROR);
      displayErrorToast(
        t(I18nKey.CONVERSATION$CLEAR_FAILED, { error: message }),
      );
    },
  });
};
