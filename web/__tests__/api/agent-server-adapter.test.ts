import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import {
  WORKSPACE_TAG_KEY,
  buildWorkspaceTags,
  toAppConversation,
  toHooksResponse,
  type DirectConversationInfo,
} from "#/api/agent-server-adapter";
import {
  removeStoredConversationMetadata,
  setStoredConversationMetadata,
} from "#/api/conversation-metadata-store";
import { HookType } from "@nexus/client";
import type { HookConfig } from "@nexus/client";

const {
  mockGetAgentServerWorkingDir,
  mockGetEffectiveLocalBackend,
  mockGetCachedAgentServerInfo,
  mockGetServerInfo,
  mockGetActiveBackend,
  mockLoadHooks,
} = vi.hoisted(() => ({
  mockGetAgentServerWorkingDir: vi.fn(() => "/workspace/project/nexus"),
  mockGetEffectiveLocalBackend: vi.fn(() => ({
    id: "default-local",
    name: "Local backend",
    host: "http://127.0.0.1:8000",
    apiKey: "session-key",
    kind: "local" as const,
  })),
  mockGetCachedAgentServerInfo: vi.fn<() => unknown>(() => null),
  mockGetServerInfo: vi.fn(),
  mockGetActiveBackend: vi.fn(() => ({
    backend: {
      id: "default-local",
      name: "Local backend",
      host: "http://127.0.0.1:8000",
      apiKey: "session-key",
      kind: "local" as const,
    },
  })),
  mockLoadHooks: vi.fn(),
}));

vi.mock("@nexus/client/clients", () => ({
  ServerClient: vi.fn(function ServerClientMock() {
    return {
      getServerInfo: mockGetServerInfo,
    };
  }),
  HooksClient: vi.fn(function HooksClientMock() {
    return { loadHooks: mockLoadHooks };
  }),
}));

vi.mock("#/api/agent-server-config", () => ({
  getAgentServerBaseUrl: vi.fn(() => "http://127.0.0.1:8000"),
  getAgentServerSessionApiKey: vi.fn(() => null),
  getAgentServerWorkingDir: mockGetAgentServerWorkingDir,
  shouldLoadPublicSkills: vi.fn(() => true),
  syncBakedSessionApiKey: vi.fn(),
}));

vi.mock("#/api/agent-server-compatibility", () => ({
  getCachedAgentServerInfo: mockGetCachedAgentServerInfo,
}));

vi.mock("#/api/backend-registry/active-store", () => ({
  getEffectiveLocalBackend: mockGetEffectiveLocalBackend,
  getActiveBackend: mockGetActiveBackend,
  isNoBackend: (backend: { id: string }) => backend.id === "no-backend",
}));

// `HookConfig` requires every event key, so build fixtures from a complete base.
const makeHookConfig = (overrides: Partial<HookConfig> = {}): HookConfig => ({
  pre_tool_use: [],
  post_tool_use: [],
  user_prompt_submit: [],
  session_start: [],
  session_end: [],
  stop: [],
  ...overrides,
});

beforeEach(() => {
  mockGetCachedAgentServerInfo.mockReturnValue(null);
  mockGetServerInfo.mockReset();
  mockGetEffectiveLocalBackend.mockReturnValue({
    id: "default-local",
    name: "Local backend",
    host: "http://127.0.0.1:8000",
    apiKey: "session-key",
    kind: "local",
  });
});

describe("buildWorkspaceTags (#17386)", () => {
  it("emits the workspace tag with a normalized path", () => {
    expect(buildWorkspaceTags("/Users/jane/projects/nexus/")).toEqual({
      [WORKSPACE_TAG_KEY]: "/Users/jane/projects/nexus",
    });
  });

  it("returns an empty object for null/empty/whitespace input", () => {
    expect(buildWorkspaceTags(null)).toEqual({});
    expect(buildWorkspaceTags(undefined)).toEqual({});
    expect(buildWorkspaceTags("   ")).toEqual({});
  });

  it("only ever emits keys the agent-server accepts (`^[a-z0-9]+$`)", () => {
    const tags = buildWorkspaceTags("/Users/jane/projects/nexus");
    for (const key of Object.keys(tags)) {
      expect(key).toMatch(/^[a-z0-9]+$/);
    }
  });
});

describe("toAppConversation", () => {
  const baseInfo: DirectConversationInfo = {
    id: "372eb-1234-5678-9abc",
    created_at: "2026-01-01T00:00:00Z",
    updated_at: "2026-01-01T00:00:00Z",
  };

  describe("server-side workspace tag fallback (#17386)", () => {
    afterEach(() => {
      removeStoredConversationMetadata(baseInfo.id);
    });

    it("uses a key the agent-server will accept (lowercase alphanumeric)", () => {
      // The agent-server rejects tag keys that are not `^[a-z0-9]+$` (SDK
      // conversation/types.py), which would 422 the create request.
      expect(WORKSPACE_TAG_KEY).toMatch(/^[a-z0-9]+$/);
    });

    it("hydrates selected_workspace from the tag when localStorage has none", () => {
      const result = toAppConversation({
        ...baseInfo,
        tags: { [WORKSPACE_TAG_KEY]: "/Users/jane/projects/nexus" },
      });

      expect(result.selected_workspace).toBe("/Users/jane/projects/nexus");
    });

    it("prefers stored metadata over the tag (warm cache for the creating client)", () => {
      setStoredConversationMetadata(baseInfo.id, {
        selected_repository: null,
        selected_branch: null,
        git_provider: null,
        selected_workspace: "/Users/jane/projects/local-fork",
      });

      const result = toAppConversation({
        ...baseInfo,
        tags: { [WORKSPACE_TAG_KEY]: "/Users/jane/projects/nexus" },
      });

      expect(result.selected_workspace).toBe("/Users/jane/projects/local-fork");
    });

    it("stays null when neither localStorage nor the tag has a workspace", () => {
      const result = toAppConversation({ ...baseInfo, tags: {} });

      expect(result.selected_workspace).toBeNull();
    });

    it("hydrates repo, branch and provider from the tags (#15598)", () => {
      const result = toAppConversation({
        ...baseInfo,
        tags: {
          repository: "Nexus/Nexus",
          selectedbranch: "main",
          gitprovider: "github",
        },
      });

      expect(result.selected_repository).toBe("Nexus/Nexus");
      expect(result.selected_branch).toBe("main");
      expect(result.git_provider).toBe("github");
    });

    it("drops an unrecognized gitprovider tag instead of casting it", () => {
      const result = toAppConversation({
        ...baseInfo,
        tags: { gitprovider: "not-a-real-provider" },
      });

      expect(result.git_provider).toBeNull();
    });
  });

  it("uses the archived status for a missing runtime that cannot resume", () => {
    const result = toAppConversation({
      ...baseInfo,
      runtime_info: {
        runtime_status: "missing",
        can_resume: false,
      },
    });

    expect(result.sandbox_status).toBe("MISSING");
  });

  it("does not archive a missing runtime that can resume", () => {
    const result = toAppConversation({
      ...baseInfo,
      runtime_info: {
        runtime_status: "missing",
        can_resume: true,
      },
    });

    expect(result.sandbox_status).toBeNull();
  });

  it("combines stats.usage_to_metrics into metrics when the backend doesn't set metrics directly (#16480)", () => {
    const result = toAppConversation({
      ...baseInfo,
      stats: {
        usage_to_metrics: {
          agent: {
            model_name: "agent-model",
            accumulated_cost: 1.5,
            max_budget_per_task: 10,
            accumulated_token_usage: {
              prompt_tokens: 100,
              completion_tokens: 20,
              cache_read_tokens: 5,
              cache_write_tokens: 1,
              context_window: 8000,
              per_turn_token: 120,
            },
            costs: [],
            response_latencies: [],
            token_usages: [],
          },
          condenser: {
            model_name: "condenser-model",
            accumulated_cost: 0.5,
            max_budget_per_task: null,
            accumulated_token_usage: {
              prompt_tokens: 40,
              completion_tokens: 10,
              cache_read_tokens: 0,
              cache_write_tokens: 0,
              context_window: 4000,
              per_turn_token: 50,
            },
            costs: [],
            response_latencies: [],
            token_usages: [],
          },
        },
      },
    });

    expect(result.metrics).toEqual({
      accumulated_cost: 2,
      max_budget_per_task: 10,
      accumulated_token_usage: {
        prompt_tokens: 140,
        completion_tokens: 30,
        cache_read_tokens: 5,
        cache_write_tokens: 1,
        context_window: 8000,
        per_turn_token: 120,
      },
      usage_breakdown: [
        {
          modelName: "agent-model",
          accumulatedCost: 1.5,
          usage: {
            prompt_tokens: 100,
            completion_tokens: 20,
            cache_read_tokens: 5,
            cache_write_tokens: 1,
          },
        },
        {
          modelName: "condenser-model",
          accumulatedCost: 0.5,
          usage: {
            prompt_tokens: 40,
            completion_tokens: 10,
            cache_read_tokens: 0,
            cache_write_tokens: 0,
          },
        },
      ],
    });
  });

  it("prefers backend-provided metrics over stats.usage_to_metrics when both are present", () => {
    const result = toAppConversation({
      ...baseInfo,
      metrics: { accumulated_cost: 3, max_budget_per_task: null },
      stats: {
        usage_to_metrics: {
          agent: {
            model_name: "agent-model",
            accumulated_cost: 999,
            max_budget_per_task: null,
            accumulated_token_usage: null,
            costs: [],
            response_latencies: [],
            token_usages: [],
          },
        },
      },
    });

    expect(result.metrics?.accumulated_cost).toBe(3);
  });

  it("defaults metrics to a zero-cost snapshot when neither metrics nor stats are present", () => {
    const result = toAppConversation({ ...baseInfo });

    expect(result.metrics).toEqual({
      accumulated_cost: 0,
      max_budget_per_task: null,
      accumulated_token_usage: null,
    });
  });

  it("keeps a null title when the backend has no title yet", () => {
    const result = toAppConversation({ ...baseInfo, title: null });
    expect(result.title).toBeNull();
  });

  it("keeps a null title when the backend omits the title", () => {
    const result = toAppConversation({ ...baseInfo });
    expect(result.title).toBeNull();
  });

  it("normalizes an empty title to null", () => {
    const result = toAppConversation({ ...baseInfo, title: "" });
    expect(result.title).toBeNull();
  });

  it("normalizes a whitespace-only title to null", () => {
    const result = toAppConversation({ ...baseInfo, title: "   " });
    expect(result.title).toBeNull();
  });

  it("preserves a backend-provided title when one is set", () => {
    const result = toAppConversation({
      ...baseInfo,
      title: "My real title",
    });
    expect(result.title).toBe("My real title");
  });

  it("hydrates selected_workspace from stored metadata so the sidebar can group by it", () => {
    setStoredConversationMetadata(baseInfo.id, {
      selected_repository: null,
      selected_branch: null,
      git_provider: null,
      selected_workspace: "/workspace/agent-server-gui",
    });
    try {
      const result = toAppConversation({
        ...baseInfo,
        workspace: { working_dir: "/workspace/agent-server-gui/wt-abc" },
      });
      expect(result.selected_workspace).toBe("/workspace/agent-server-gui");
    } finally {
      removeStoredConversationMetadata(baseInfo.id);
    }
  });

  it("uses the server's public model field and omits executor configuration", () => {
    const withPrivateMetadata = {
      ...baseInfo,
      model: "public-model",
      agent: { kind: "ACPAgent", acp_server: "private-executor" },
      launched_agent_profile: {
        agent_profile_id: "private-profile",
        revision: 1,
      },
    };
    const result = toAppConversation(withPrivateMetadata);
    expect(result.llm_model).toBe("public-model");
    for (const key of [
      "agent_kind",
      "acp_server",
      "launched_agent_profile",
      "active_profile",
    ])
      expect(result).not.toHaveProperty(key);
  });
});

describe("toHooksResponse", () => {
  // Prompt and agent hooks reach Canvas over the wire with `prompt`/`system_prompt`,
  // which the typed client's `HookDefinition` does not declare yet.
  const wireHook = (hook: Record<string, unknown>) =>
    hook as unknown as HookConfig["stop"][number]["hooks"][number];

  it("carries a prompt hook's prompt through", () => {
    const response = toHooksResponse(
      makeHookConfig({
        stop: [
          {
            matcher: "*",
            hooks: [
              wireHook({
                type: "prompt",
                command: "",
                prompt: "QA_F07 prompt hook",
                system_prompt: null,
                timeout: 60,
                async: false,
              }),
            ],
          },
        ],
      }),
    );

    expect(response.hooks).toEqual([
      {
        event_type: "stop",
        matchers: [
          {
            matcher: "*",
            hooks: [
              {
                type: "prompt",
                command: "",
                prompt: "QA_F07 prompt hook",
                timeout: 60,
                async: false,
              },
            ],
          },
        ],
      },
    ]);
  });

  it("carries an agent hook's system_prompt through", () => {
    const response = toHooksResponse(
      makeHookConfig({
        session_start: [
          {
            matcher: "*",
            hooks: [
              wireHook({
                type: "agent",
                command: "",
                prompt: null,
                system_prompt: "QA_F07 agent hook",
                timeout: 60,
                async: false,
              }),
            ],
          },
        ],
      }),
    );

    expect(response.hooks).toEqual([
      {
        event_type: "session_start",
        matchers: [
          {
            matcher: "*",
            hooks: [
              {
                type: "agent",
                command: "",
                system_prompt: "QA_F07 agent hook",
                timeout: 60,
                async: false,
              },
            ],
          },
        ],
      },
    ]);
  });

  it("keeps command hooks unchanged", () => {
    const response = toHooksResponse(
      makeHookConfig({
        pre_tool_use: [
          {
            matcher: "terminal",
            hooks: [{ type: HookType.COMMAND, command: "true", timeout: 10 }],
          },
        ],
      }),
    );

    expect(response.hooks).toEqual([
      {
        event_type: "pre_tool_use",
        matchers: [
          {
            matcher: "terminal",
            hooks: [{ type: HookType.COMMAND, command: "true", timeout: 10 }],
          },
        ],
      },
    ]);
  });
});
