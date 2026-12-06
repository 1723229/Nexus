import { create } from "zustand";

interface ConversationProjectFilter {
  projectId: number | null;
  select: (projectId: number | null) => void;
}

export const useConversationProjectFilter = create<ConversationProjectFilter>(
  (set) => ({
    projectId: null,
    select: (projectId) => set({ projectId }),
  }),
);
