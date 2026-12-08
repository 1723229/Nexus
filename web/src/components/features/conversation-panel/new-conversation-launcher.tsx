import React from "react";
import { useOpenNewChat } from "#/hooks/use-open-new-chat";

export type NewConversationTriggerProps = {
  onClick: () => void;
  disabled: boolean;
};

export interface NewConversationLauncherProps {
  projectId?: number;
  trigger: (props: NewConversationTriggerProps) => React.ReactNode;
}

/** Opens the composer for this project. Sending the first message starts the conversation. */
export function NewConversationLauncher({
  trigger,
  projectId,
}: NewConversationLauncherProps) {
  const { open, pending } = useOpenNewChat();
  return <>{trigger({ onClick: () => void open(projectId), disabled: pending })}</>;
}
