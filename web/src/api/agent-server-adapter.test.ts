import { describe, expect, it } from "vitest";
import { CANVAS_UI_CLIENT_TOOL_NAME } from "#/constants/canvas-ui";
import { REQUEST_SECRET_TOOL_NAME } from "#/constants/secret-request";
import { DEFAULT_SETTINGS } from "#/services/settings";
import type { Settings } from "#/types/settings";
import {
  ACP_SERVER_TAG_KEY,
  APP_SOURCE,
  CLIENT_SOURCE_TAG_KEY,
  buildStartConversationRequest,
} from "./agent-server-adapter";

function makeSettings(agentSettings: Settings["agent_settings"]): Settings {
  return {
    ...DEFAULT_SETTINGS,
    agent_settings: agentSettings,
    conversation_settings: {
      confirmation_mode: false,
      security_analyzer: null,
      max_iterations: 20,
    },
  };
}

describe("buildStartConversationRequest", () => {
  it("does not admit a skill named mid-sentence rather than invoked", () => {
    const payload = buildStartConversationRequest({
      settings: makeSettings({ agent_kind: "nexus" }),
      agentProfileId: "profile-xyz",
      agentProfileKind: "nexus",
      query: "tell me what /standup-digest:setup would do",
    });

    expect(payload.agent_launch_additions).toBeUndefined();
  });

  it("sends no skills to an ACP agent when none are enabled", () => {
    const payload = buildStartConversationRequest({
      settings: { ...makeSettings({ agent_kind: "acp" }), enabled_skills: [] },
      agentProfileId: "profile-acp",
      agentProfileKind: "acp",
    });

    expect(payload.agent_launch_additions).toBeUndefined();
  });

  it("does not send the enabled catalog to an Nexus profile, which selects its own", () => {
    const payload = buildStartConversationRequest({
      settings: {
        ...makeSettings({ agent_kind: "nexus" }),
        enabled_skills: ["nexus-automation"],
      },
      agentProfileId: "profile-xyz",
      agentProfileKind: "nexus",
    });

    expect(payload.agent_launch_additions).toBeUndefined();
  });
});

describe("buildStartConversationRequest — execution runtime", () => {
  it("requests DockerExecutionWorkspace from Docker execution servers", () => {
    const payload = buildStartConversationRequest({
      settings: makeSettings({ agent_kind: "nexus" }),
      agentProfileId: "profile-xyz",
      workingDir: "/host/workspace",
      executionRuntime: "docker",
    });

    expect(payload.workspace).toEqual({
      kind: "DockerExecutionWorkspace",
      working_dir: "/workspace",
    });
    expect(payload.worktree).toBe(false);
  });

  it("keeps LocalWorkspace for local and older servers", () => {
    const payload = buildStartConversationRequest({
      settings: makeSettings({ agent_kind: "nexus" }),
      agentProfileId: "profile-xyz",
      workingDir: "/host/workspace",
    });

    expect(payload.workspace).toEqual({
      kind: "LocalWorkspace",
      working_dir: "/host/workspace",
    });
  });
});

describe("buildStartConversationRequest — agentProfileId path", () => {
  it("sends agent_profile_id and omits agent_settings (mutually exclusive)", () => {
    const settings = makeSettings({
      agent_kind: "nexus",
      llm: { model: "litellm_proxy/openai/gpt-5.5", api_key: "sk-test" },
    });

    const payload = buildStartConversationRequest({
      settings,
      agentProfileId: "profile-xyz",
      agentProfileKind: "nexus",
    });

    expect(payload.agent_profile_id).toBe("profile-xyz");
    expect(payload.agent_settings).toBeUndefined();
    expect(payload.agent_launch_additions).toBeUndefined();
    expect(payload.client_tools.map((tool) => tool.name)).toEqual([
      CANVAS_UI_CLIENT_TOOL_NAME,
      REQUEST_SECRET_TOOL_NAME,
    ]);
  });

  it("carries a per-launch LLM override", () => {
    const payload = buildStartConversationRequest({
      settings: makeSettings({ agent_kind: "nexus" }),
      agentProfileId: "profile-xyz",
      agentProfileKind: "nexus",
      llmProfileOverride: "fast",
    });

    expect(payload.agent_launch_additions).toEqual({
      llm_profile_ref: "fast",
    });
  });
  it("stamps the launched ACP profile's server as the ACP server tag", () => {
    const tagsFor = (agentProfileKind: "acp" | "nexus", acpServer?: string) =>
      buildStartConversationRequest({
        // Global settings name another ACP server; the profile decides.
        settings: makeSettings({ agent_kind: "acp", acp_server: "codex" }),
        agentProfileId: "profile-xyz",
        agentProfileKind,
        acpServer,
      }).tags;

    expect(tagsFor("acp", "claude-code")).toEqual({
      [ACP_SERVER_TAG_KEY]: "claude-code",
      [CLIENT_SOURCE_TAG_KEY]: APP_SOURCE,
    });
    expect(tagsFor("nexus")).toEqual({
      [CLIENT_SOURCE_TAG_KEY]: APP_SOURCE,
    });
  });
});
