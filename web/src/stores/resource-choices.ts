import { create } from "zustand";
import { useConversationLaunchStore } from "./conversation-launch-store";
import { useConversationStore } from "./conversation-store";
import { useConversationProjectFilter } from "./conversation-project-filter-store";

const HOME_DRAFT_PREFIX = "nexus:home-prompt-draft";
export const homePromptDraftKey = (
  accountId: number,
  projectId = useConversationProjectFilter.getState().projectId,
) =>
  `${HOME_DRAFT_PREFIX}:${accountId}${projectId === null ? "" : `:project:${projectId}`}`;
const pinsKey = (accountId: number, projectId: number | null) =>
  `${homePromptDraftKey(accountId, projectId)}:pins`;
const PROJECT_KEY = "nexus:selected-project";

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
  let projectId: number | null = null;
  try {
    const prefix = `${HOME_DRAFT_PREFIX}:${accountId}`;
    for (const key of Object.keys(sessionStorage)) {
      if (
        (key === HOME_DRAFT_PREFIX ||
          key.startsWith(`${HOME_DRAFT_PREFIX}:`)) &&
        !(
          accountId !== null &&
          (key === prefix || key.startsWith(`${prefix}:`))
        )
      )
        sessionStorage.removeItem(key);
    }
    const saved = JSON.parse(sessionStorage.getItem(PROJECT_KEY) ?? "null");
    if (
      accountId !== null &&
      saved?.accountId === accountId &&
      Number.isSafeInteger(saved.projectId) &&
      saved.projectId > 0
    )
      projectId = saved.projectId;
    else sessionStorage.removeItem(PROJECT_KEY);
  } catch {
    // Storage can be unavailable in embedded browsers.
  }
  useConversationStore.setState(useConversationStore.getInitialState());
  useConversationLaunchStore.setState({ launches: {}, homeDrafts: {} });
  useResourceChoices.setState({ accountId: undefined, choices: [] });
  useConversationProjectFilter.getState().select(projectId);
  useResourceChoices.setState({
    accountId,
    choices: readChoices(accountId, projectId),
  });
}

function readChoices(
  accountId: number | null,
  projectId: number | null,
): ResourceChoice[] {
  if (accountId === null) return [];
  try {
    const saved: unknown = JSON.parse(
      sessionStorage.getItem(pinsKey(accountId, projectId)) ?? "[]",
    );
    if (Array.isArray(saved) && saved.every(isResourceChoice)) return saved;
  } catch {
    /* Storage can be unavailable. */
  }
  return [];
}

useConversationProjectFilter.subscribe(({ projectId }, previous) => {
  const { accountId } = useResourceChoices.getState();
  if (accountId == null || projectId === previous.projectId) return;
  try {
    sessionStorage.setItem(
      PROJECT_KEY,
      JSON.stringify({ accountId, projectId }),
    );
  } catch {
    /* In-memory selection still applies. */
  }
  useResourceChoices.setState({ choices: readChoices(accountId, projectId) });
});

useResourceChoices.subscribe(({ accountId, choices }, previous) => {
  if (
    accountId == null ||
    choices === previous.choices ||
    accountId !== previous.accountId
  )
    return;
  const key = pinsKey(
    accountId,
    useConversationProjectFilter.getState().projectId,
  );
  try {
    if (choices.length) sessionStorage.setItem(key, JSON.stringify(choices));
    else sessionStorage.removeItem(key);
  } catch {
    // In-memory selections still apply to this launch.
  }
});
