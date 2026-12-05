import { create } from "zustand";
import { randomUUID } from "#/utils/random-uuid";

export const CONVERSATION_LAUNCH_PREFIX = "launch-";

export interface ConversationLaunch {
  id: string;
  message: string;
  targetId?: string;
  error?: string;
  /** The failure was about timing or capacity, so sending the same message again later can work. */
  retryable?: boolean;
  retry?: HomeDraft;
}

export interface HomeDraft {
  files: File[];
  images: File[];
  profileId: number | null;
  createdId?: string;
  pendingSend?: { id: string; prompt: string; text: string };
}

interface LaunchState {
  launches: Record<string, ConversationLaunch>;
  homeDraft?: HomeDraft;
  setHomeDraft: (draft?: HomeDraft) => void;
  begin: (message: string) => string;
  update: (
    id: string,
    update: Partial<
      Pick<ConversationLaunch, "targetId" | "error" | "retryable" | "retry">
    >,
  ) => void;
  remove: (id: string) => void;
}

// In-memory handoff only: a launch id is never sent to the server.
export const useConversationLaunchStore = create<LaunchState>((set) => ({
  launches: {},
  setHomeDraft: (homeDraft) => set({ homeDraft }),
  begin: (message) => {
    const id = `${CONVERSATION_LAUNCH_PREFIX}${randomUUID()}`;
    set((state) => ({
      launches: { ...state.launches, [id]: { id, message } },
    }));
    return id;
  },
  update: (id, update) =>
    set((state) =>
      state.launches[id]
        ? {
            launches: {
              ...state.launches,
              [id]: { ...state.launches[id], ...update },
            },
          }
        : state,
    ),
  remove: (id) =>
    set((state) => {
      const { [id]: _removed, ...launches } = state.launches;
      return { launches };
    }),
}));
