import { beforeEach, describe, expect, it, vi } from "vitest";
import AcpService from "#/api/acp-service/acp-service.api";

const discoverModels = vi.hoisted(() => vi.fn());
vi.mock("@nexus/client/clients", () => ({
  ACPClient: class {
    discoverModels = discoverModels;
  },
}));
vi.mock("#/api/agent-server-client-options", () => ({
  getAgentServerClientOptions: () => ({
    host: "http://localhost",
    workingDir: "/",
  }),
}));

beforeEach(() => vi.clearAllMocks());

describe("AcpService.discoverModels", () => {
  it("sends the built-in agent and the saved secrets by reference", async () => {
    discoverModels.mockResolvedValue({ current_model_id: "default" });

    await expect(
      AcpService.discoverModels("claude-code", ["ANTHROPIC_API_KEY"]),
    ).resolves.toEqual({ current_model_id: "default" });

    expect(discoverModels).toHaveBeenCalledWith({
      agent_settings: { agent_kind: "acp", acp_server: "claude-code" },
      secrets: {
        ANTHROPIC_API_KEY: expect.objectContaining({
          kind: "LookupSecret",
          url: "/api/settings/secrets/ANTHROPIC_API_KEY",
        }),
      },
    });
  });
});
