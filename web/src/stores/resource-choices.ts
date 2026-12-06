import { create } from "zustand";
import { useConversationLaunchStore } from "./conversation-launch-store";
import { useConversationStore } from "./conversation-store";
import { useConversationProjectFilter } from "./conversation-project-filter-store";

const HOME_DRAFT_PREFIX = "nexus:home-prompt-draft";
export const homePromptDraftKey = (accountId: number) =>
  `${HOME_DRAFT_PREFIX}:${accountId}`;
const pinsKey = (accountId: number) => `${homePromptDraftKey(accountId)}:pins`;

export interface ResourceChoice {
  kind: "skill" | "mcp";
  resource_id: number;
  version_id: number;
  name: string;
}
export interface ResourcePin {
  resource_id: number;
  version_id: number;
}
export const useResourceChoices = create<{
  accountId: number | null | undefined;
  choices: ResourceChoice[];
  add: (choice: ResourceChoice) => void;
  remove: (choice: ResourceChoice) => void;
  clear: () => void;
}>((set) => ({
  accountId: undefined,
  choices: [],
  add: (choice) =>
    set((state) => ({
      choices: [
        ...state.choices.filter(
          (item) => item.kind !== choice.kind || item.name !== choice.name,
        ),
        choice,
      ],
    })),
  remove: (choice) =>
    set((state) => ({
      choices: state.choices.filter(
        (item) =>
          !(
            item.kind === choice.kind && item.resource_id === choice.resource_id
          ),
      ),
    })),
  clear: () => set({ choices: [] }),
}));

function isResourceChoice(value: unknown): value is ResourceChoice {
  if (!value || typeof value !== "object") return false;
  const item = value as Partial<ResourceChoice>;
  return (
    (item.kind === "skill" || item.kind === "mcp") &&
    Number.isSafeInteger(item.resource_id) &&
    Number.isSafeInteger(item.version_id) &&
    typeof item.name === "string"
  );
}

/** Bind the composer before rendering an authenticated route. Only this tab's current account may restore a draft. */
export function bindHomeComposerAccount(accountId: number | null) {
  if (useResourceChoices.getState().accountId === accountId) return;
  let choices: ResourceChoice[] = [];
  try {
    const keep =
      accountId === null
        ? []
        : [homePromptDraftKey(accountId), pinsKey(accountId)];
    for (const key of Object.keys(sessionStorage)) {
      if (
        (key === HOME_DRAFT_PREFIX ||
          key.startsWith(`${HOME_DRAFT_PREFIX}:`)) &&
        !keep.includes(key)
      )
        sessionStorage.removeItem(key);
    }
    if (accountId !== null) {
      const saved: unknown = JSON.parse(
        sessionStorage.getItem(pinsKey(accountId)) ?? "[]",
      );
      if (Array.isArray(saved) && saved.every(isResourceChoice))
        choices = saved;
    }
  } catch {
    // Storage can be unavailable in embedded browsers.
  }
  useConversationStore.setState(useConversationStore.getInitialState());
  useConversationLaunchStore.setState({ launches: {}, homeDraft: undefined });
  useConversationProjectFilter.getState().select(null);
  useResourceChoices.setState({ accountId, choices });
}

useResourceChoices.subscribe(({ accountId, choices }, previous) => {
  if (accountId == null || choices === previous.choices) return;
  try {
    if (choices.length)
      sessionStorage.setItem(pinsKey(accountId), JSON.stringify(choices));
    else sessionStorage.removeItem(pinsKey(accountId));
  } catch {
    // In-memory selections still apply to this launch.
  }
});
