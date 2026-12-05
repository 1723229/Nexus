import { FileClient } from "@nexus/client/clients";
import { RemoteWorkspace } from "@nexus/client/workspace/remote-workspace";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { __resetActiveStoreForTests } from "#/api/backend-registry/active-store";
import AgentServerRuntimeService from "#/api/runtime-service/agent-server-runtime-service";
import { getAgentServerClientOptions } from "#/api/agent-server-client-options";

// ─── SDK client mocks ───────────────────────────────────────────────────────

const { executeCommandMock, downloadFileMock } = vi.hoisted(() => ({
  executeCommandMock: vi.fn(),
  downloadFileMock: vi.fn(),
}));

vi.mock("@nexus/client/workspace/remote-workspace", () => ({
  RemoteWorkspace: vi.fn(function RemoteWorkspaceMock() {
    return { executeCommand: executeCommandMock };
  }),
}));

vi.mock("@nexus/client/clients", () => ({
  FileClient: vi.fn(function FileClientMock() {
    return { downloadFile: downloadFileMock };
  }),
}));

vi.mock("#/api/agent-server-client-options", () => ({
  getAgentServerClientOptions: vi.fn(() => ({
    host: "http://local-agent.example.com",
    apiKey: "local-key",
    workingDir: "/workspace/project",
  })),
}));

// ─── Backend fixtures ────────────────────────────────────────────────────────

const SESSION_KEY = "session-key-abc";

// ─── Helpers ─────────────────────────────────────────────────────────────────

// ─── Setup ───────────────────────────────────────────────────────────────────

beforeEach(() => {
  window.localStorage.clear();
  __resetActiveStoreForTests();
  vi.mocked(RemoteWorkspace).mockClear();
  vi.mocked(FileClient).mockClear();
  executeCommandMock.mockReset();
  downloadFileMock.mockReset();
  vi.mocked(getAgentServerClientOptions).mockReset();
  vi.mocked(getAgentServerClientOptions).mockReturnValue({
    host: "http://local-agent.example.com",
    apiKey: "local-key",
    workingDir: "/workspace/project",
  });
});

afterEach(() => {
  window.localStorage.clear();
  __resetActiveStoreForTests();
});

// ─── executeCommand ──────────────────────────────────────────────────────────

describe("AgentServerRuntimeService.executeCommand", () => {
  describe("local backend", () => {
    it("creates RemoteWorkspace with resolved options and delegates", async () => {
      executeCommandMock.mockResolvedValue({
        exit_code: 0,
        stdout: "main\n",
        stderr: "",
      });

      const result = await AgentServerRuntimeService.executeCommand(
        "http://local-agent.example.com/api/conversations/conv-1",
        SESSION_KEY,
        "git rev-parse --abbrev-ref HEAD",
        "/workspace/project",
        10,
      );

      expect(RemoteWorkspace).toHaveBeenCalledTimes(1);
      expect(getAgentServerClientOptions).toHaveBeenCalledWith({
        conversationUrl:
          "http://local-agent.example.com/api/conversations/conv-1",
        sessionApiKey: SESSION_KEY,
      });
      expect(executeCommandMock).toHaveBeenCalledWith(
        "git rev-parse --abbrev-ref HEAD",
        "/workspace/project",
        10,
      );
      expect(result).toEqual({ exit_code: 0, stdout: "main\n", stderr: "" });
    });

    it("does not pass the command timeout into the client options (unit mismatch)", async () => {
      // The SDK HttpClient timeout is in ms; `timeout` here is seconds. The
      // SDK's executeCommand sets its own (timeout+10)*1000 ms per-request
      // timeout, so the client default must stay unset (60s) — never the raw
      // seconds value.
      executeCommandMock.mockResolvedValue({ exit_code: 0, stdout: "" });

      await AgentServerRuntimeService.executeCommand(
        "http://local-agent.example.com/api/conversations/conv-1",
        SESSION_KEY,
        "ls",
        "/",
        5,
      );

      expect(getAgentServerClientOptions).toHaveBeenCalledWith({
        conversationUrl:
          "http://local-agent.example.com/api/conversations/conv-1",
        sessionApiKey: SESSION_KEY,
      });
    });

    it("coerces missing stdout/stderr/exit_code to safe defaults", async () => {
      executeCommandMock.mockResolvedValue({});

      const result = await AgentServerRuntimeService.executeCommand(
        "http://local-agent.example.com/api/conversations/conv-1",
        SESSION_KEY,
        "true",
      );

      expect(result).toEqual({ exit_code: -1, stdout: "", stderr: "" });
    });
  });
});

// ─── downloadFile ─────────────────────────────────────────────────────────────

describe("AgentServerRuntimeService.downloadFile", () => {
  describe("local backend", () => {
    it("creates FileClient with resolved options and returns the ArrayBuffer", async () => {
      const fileBytes = new TextEncoder().encode("# README");
      downloadFileMock.mockResolvedValue(fileBytes.buffer);

      const result = await AgentServerRuntimeService.downloadFile(
        "http://local-agent.example.com/api/conversations/conv-1",
        SESSION_KEY,
        "/workspace/project/README.md",
      );

      expect(FileClient).toHaveBeenCalledTimes(1);
      expect(downloadFileMock).toHaveBeenCalledWith(
        "/workspace/project/README.md",
      );
      expect(result).toBe(fileBytes.buffer);
    });
  });
});
