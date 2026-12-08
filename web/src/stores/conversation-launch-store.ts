import { create } from "zustand";
import { randomUUID } from "#/utils/random-uuid";
import type { ResourceChoice } from "./resource-choices";

export const CONVERSATION_LAUNCH_PREFIX = "launch-";

export interface ConversationLaunch {
  id: string;
  message: string;
  title?: string;
  attachmentNames: string[];
  targetId?: string;
  socketReady?: boolean;
  sent?: boolean;
  error?: string;
  /** The failure was about timing or capacity, so sending the same message again later can work. */
  retryable?: boolean;
  retry?: HomeDraft;
}

export interface HomeDraft {
  files: File[];
  images: File[];
  imagesMarkedUploadAsFile?: string[];
  pastedImageNames?: string[];
  projectId?: number | null;
  choices?: ResourceChoice[];
  acpEffort?: string;
  effortModel?: string | null;
  appliedEffort?: string;
  createdId?: string;
  pendingSend?: { id: string; prompt: string; text: string };
}

interface LaunchState {
  launches: Record<string, ConversationLaunch>;
  homeDrafts: Record<string, HomeDraft>;
  setHomeDraft: (projectId: number | null, draft?: HomeDraft) => void;
  begin: (
    message: string,
    title?: string,
    attachmentNames?: string[],
  ) => string;
  update: (
    id: string,
    update: Partial<
      Pick<
        ConversationLaunch,
        "targetId" | "socketReady" | "sent" | "error" | "retryable" | "retry"
      >
    >,
  ) => void;
  remove: (id: string) => void;
}

// In-memory handoff only: a launch id is never sent to the server.
export const useConversationLaunchStore = create<LaunchState>((set) => ({
  launches: {},
  homeDrafts: {},
  setHomeDraft: (projectId, draft) =>
    set((state) => {
      const homeDrafts = { ...state.homeDrafts };
      const key = projectId ?? "none";
      if (draft) homeDrafts[key] = draft;
      else delete homeDrafts[key];
      return { homeDrafts };
    }),
  begin: (message, title, attachmentNames = []) => {
    const id = `${CONVERSATION_LAUNCH_PREFIX}${randomUUID()}`;
    set((state) => ({
      launches: {
        ...state.launches,
        [id]: { id, message, title, attachmentNames },
      },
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

/** Let the conversation subscribe to live deltas first. Offline sockets must not block HTTP delivery. */
export function waitForLaunchSocket(id: string, targetId: string) {
  const store = useConversationLaunchStore;
  store.getState().update(id, { targetId });
  return new Promise<void>((resolve) => {
    const finish = () => {
      clearTimeout(timer);
      unsubscribe();
      resolve();
    };
    const observe = ({ launches }: LaunchState) => {
      if (!launches[id] || launches[id].socketReady) finish();
    };
    const unsubscribe = store.subscribe(observe);
    const timer = setTimeout(finish, 2_000);
    observe(store.getState());
  });
}
