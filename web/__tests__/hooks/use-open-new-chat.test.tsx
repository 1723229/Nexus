import { act, renderHook } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { useOpenNewChat } from "#/hooks/use-open-new-chat";

const cfg = vi.hoisted(() => ({
  backend: {
    id: "default-local",
    host: "http://platform.local",
    authMode: undefined as string | undefined,
  },
  path: "/projects",
  findDraft: vi.fn(),
  navigate: vi.fn(),
  toast: vi.fn(),
}));
vi.mock("#/api/backend-registry/active-store", () => ({
  getActiveBackend: () => ({ backend: cfg.backend }),
}));
vi.mock("#/api/agent-server-config", () => ({
  getAgentServerBaseUrl: () => "http://platform.local",
}));
vi.mock("#/api/nexus-conversation/nexus-conversation.api", () => ({
  default: { findDraft: cfg.findDraft },
}));
vi.mock("#/context/navigation-context", () => ({
  useNavigation: () => ({
    navigate: cfg.navigate,
    getCurrentPath: () => cfg.path,
  }),
}));
vi.mock("#/utils/custom-toast-handlers", () => ({
  displayErrorToast: cfg.toast,
}));

beforeEach(() => {
  vi.resetAllMocks();
  cfg.backend = {
    id: "default-local",
    host: "http://platform.local",
    authMode: undefined,
  };
  cfg.path = "/projects";
});

async function open() {
  const { result } = renderHook(useOpenNewChat);
  await act(async () => result.current.open());
}

describe("opening a conversation composer", () => {
  it.each(["api-key", undefined])(
    "does not attempt the platform API on a registered direct backend (%s)",
    async (authMode) => {
      cfg.backend = { ...cfg.backend, host: "http://agent.local", authMode };
      await open();
      expect(cfg.findDraft).not.toHaveBeenCalled();
      expect(cfg.navigate).toHaveBeenCalledWith("/conversations");
    },
  );

  it("returns to a usable platform draft", async () => {
    cfg.findDraft.mockResolvedValue({ id: "draft-id" });
    await open();
    expect(cfg.navigate).toHaveBeenCalledWith("/conversations/draft-id");
  });

  it("does not hide a real service outage", async () => {
    cfg.findDraft.mockRejectedValue(
      Object.assign(new Error("unavailable"), {
        name: "HttpError",
        status: 503,
      }),
    );
    await open();
    expect(cfg.navigate).not.toHaveBeenCalled();
    expect(cfg.toast).toHaveBeenCalledOnce();
  });

  it("ignores an obsolete draft response after navigation", async () => {
    cfg.findDraft.mockImplementation(() => {
      cfg.path = "/settings";
      return Promise.resolve({ id: "old-draft" });
    });
    await open();
    expect(cfg.navigate).not.toHaveBeenCalled();
    expect(cfg.toast).not.toHaveBeenCalled();
  });
});
