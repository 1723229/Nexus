import { afterEach, beforeEach, describe, expect, it } from "vitest";
import {
  clearLastConversationId,
  LAST_CONVERSATION_STORAGE_KEY,
  setLastConversationId,
} from "#/api/backend-registry/last-conversation-store";

const readStoredMap = (): Record<string, string> =>
  JSON.parse(
    window.localStorage.getItem(LAST_CONVERSATION_STORAGE_KEY) ?? "{}",
  ) as Record<string, string>;

beforeEach(() => {
  window.localStorage.clear();
});

afterEach(() => {
  window.localStorage.clear();
});

describe("last-conversation-store", () => {
  it("remembers the most recently selected conversation per backend", () => {
    setLastConversationId("backend-a", "convo-a-1");
    setLastConversationId("backend-b", "convo-b-1");

    expect(readStoredMap()).toEqual({
      "backend-a": "convo-a-1",
      "backend-b": "convo-b-1",
    });

    // The most recent selection wins…
    setLastConversationId("backend-a", "convo-a-2");
    // …without affecting other backends.
    expect(readStoredMap()).toEqual({
      "backend-a": "convo-a-2",
      "backend-b": "convo-b-1",
    });
  });

  it("clears a backend's slot without touching others", () => {
    setLastConversationId("backend-a", "convo-a");
    setLastConversationId("backend-b", "convo-b");

    clearLastConversationId("backend-a");

    expect(readStoredMap()).toEqual({ "backend-b": "convo-b" });
  });

  it("ignores empty conversation ids on write", () => {
    setLastConversationId("backend-a", "");
    expect(
      window.localStorage.getItem(LAST_CONVERSATION_STORAGE_KEY),
    ).toBeNull();
  });

  it("survives malformed JSON in storage", () => {
    window.localStorage.setItem(LAST_CONVERSATION_STORAGE_KEY, "not-json");
    // A subsequent write recovers the storage shape.
    setLastConversationId("backend-a", "convo-a");
    expect(readStoredMap()).toEqual({ "backend-a": "convo-a" });
  });
});
