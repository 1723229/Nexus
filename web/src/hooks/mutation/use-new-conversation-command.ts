import { useOpenNewChat } from "#/hooks/use-open-new-chat";

export function useNewConversationCommand() {
  const { open, pending } = useOpenNewChat();
  return { mutate: open, isPending: pending };
}
