import { describe, expect, it } from "vitest";
import { hasConversationStarted } from "#/components/features/chat/components/resolve-picker-kind";

describe("hasConversationStarted", () => {
  const empty = {
    isLoadingHistory: false,
    hasUserEvents: false,
    hasPendingUserMessages: false,
    hasSubstantiveAgentActions: false,
    hasModelEntries: false,
  };

  it("keeps a fully loaded blank conversation in pre-run state", () => {
    expect(hasConversationStarted(empty)).toBe(false);
  });

  it.each([
    "isLoadingHistory",
    "hasUserEvents",
    "hasPendingUserMessages",
    "hasSubstantiveAgentActions",
    "hasModelEntries",
  ] as const)("treats %s as started", (field) => {
    expect(hasConversationStarted({ ...empty, [field]: true })).toBe(true);
  });
});
