import React from "react";
import { useCreateConversation } from "#/hooks/mutation/use-create-conversation";
import { useNavigation } from "#/context/navigation-context";
import { useIsCreatingConversation } from "#/hooks/use-is-creating-conversation";

export type NewConversationTriggerProps = {
  onClick: () => void;
  disabled: boolean;
};

export interface NewConversationLauncherProps {
  projectId?: number;
  trigger: (props: NewConversationTriggerProps) => React.ReactNode;
}

/** Starts a new conversation on click and opens it. */
export function NewConversationLauncher({
  trigger,
  projectId,
}: NewConversationLauncherProps) {
  const { navigate } = useNavigation();
  const { mutate: createConversation, isPending } = useCreateConversation();
  const isCreatingElsewhere = useIsCreatingConversation();
  const isCreating = isPending || isCreatingElsewhere;

  const launch = () => {
    if (isCreating) return;
    createConversation(
      { entryPoint: "sidebar_new_conversation", projectId },
      {
        onSuccess: (data) => navigate(`/conversations/${data.conversation_id}`),
      },
    );
  };

  return <>{trigger({ onClick: launch, disabled: isCreating })}</>;
}
