import { beforeEach, expect, it } from "vitest";
import {
  bindHomeComposerAccount,
  homePromptDraftKey,
  useResourceChoices,
} from "#/stores/resource-choices";
import { useConversationLaunchStore } from "#/stores/conversation-launch-store";
import { useConversationStore } from "#/stores/conversation-store";
import { useConversationProjectFilter } from "#/stores/conversation-project-filter-store";

beforeEach(() => {
  sessionStorage.clear();
  useResourceChoices.setState(useResourceChoices.getInitialState());
});

it("discards unattributed legacy text, restores exact pins on reload, and clears all launch state on identity changes", () => {
  sessionStorage.setItem("nexus:home-prompt-draft", "unknown owner");
  bindHomeComposerAccount(12);
  expect(sessionStorage.getItem("nexus:home-prompt-draft")).toBeNull();
  const pin = {
    kind: "mcp" as const,
    resource_id: 7,
    version_id: 18,
    name: "reports",
  };
  useResourceChoices.getState().add(pin);
  sessionStorage.setItem(homePromptDraftKey(12), "private message");
  useResourceChoices.setState(useResourceChoices.getInitialState());
  bindHomeComposerAccount(12);
  expect(useResourceChoices.getState().choices).toEqual([pin]);
  expect(sessionStorage.getItem(homePromptDraftKey(12))).toBe(
    "private message",
  );

  const file = new File(["private"], "private.txt");
  useConversationStore.getState().addFiles([file]);
  useConversationStore.getState().setMessageToSend("private retry", "home");
  const launch = useConversationLaunchStore.getState().begin("private run");
  useConversationLaunchStore
    .getState()
    .setHomeDraft({
      files: [file],
      images: [],
      profileId: null,
      choices: [pin],
    });
  useConversationProjectFilter.getState().select(8);
  bindHomeComposerAccount(13);
  expect(sessionStorage.getItem(homePromptDraftKey(12))).toBeNull();
  expect(useConversationStore.getState().files).toEqual([]);
  expect(useConversationStore.getState().messageToSend).toBeNull();
  expect(useResourceChoices.getState().choices).toEqual([]);
  expect(useConversationProjectFilter.getState().projectId).toBeNull();
  expect(useConversationLaunchStore.getState().homeDraft).toBeUndefined();
  useConversationLaunchStore
    .getState()
    .update(launch, { targetId: "late-result" });
  expect(useConversationLaunchStore.getState().launches).toEqual({});
});
