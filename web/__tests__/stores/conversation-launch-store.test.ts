import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  useConversationLaunchStore as store,
  waitForLaunchSocket,
} from "#/stores/conversation-launch-store";

beforeEach(() => {
  store.setState({ launches: {} });
  vi.useFakeTimers();
});

afterEach(() => {
  vi.useRealTimers();
});

describe("the first-turn socket handoff", () => {
  it("publishes the target, waits for that launch only, and clears the fallback", async () => {
    const id = store.getState().begin("My first message");
    const other = store.getState().begin("Another chat");
    const submitted = vi.fn();
    const ready = waitForLaunchSocket(id, "first-chat").then(submitted);

    expect(store.getState().launches[id].targetId).toBe("first-chat");
    store.getState().update(other, { socketReady: true });
    await vi.advanceTimersByTimeAsync(1);
    expect(submitted).not.toHaveBeenCalled();

    store.getState().update(id, { socketReady: true });
    await ready;
    expect(submitted).toHaveBeenCalledOnce();
    expect(vi.getTimerCount()).toBe(0);
  });

  it("lets HTTP deliver when the live socket does not become ready", async () => {
    const id = store.getState().begin("My first message");
    const submitted = vi.fn();
    const ready = waitForLaunchSocket(id, "first-chat").then(submitted);

    await vi.advanceTimersByTimeAsync(1_999);
    expect(submitted).not.toHaveBeenCalled();
    await vi.advanceTimersByTimeAsync(1);
    await ready;
    expect(submitted).toHaveBeenCalledOnce();
    expect(store.getState().launches[id].targetId).toBe("first-chat");
  });

  it("unblocks a cancelled launch immediately so the caller can abandon the send", async () => {
    const id = store.getState().begin("My first message");
    const ready = waitForLaunchSocket(id, "first-chat");

    store.getState().remove(id);
    await ready;
    expect(store.getState().launches[id]).toBeUndefined();
    expect(vi.getTimerCount()).toBe(0);
  });
});
