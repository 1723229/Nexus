import { FileClient } from "@nexus/client/clients";
import { RemoteWorkspace } from "@nexus/client/workspace/remote-workspace";
import { getAgentServerClientOptions } from "#/api/agent-server-client-options";

export interface CommandResult {
  exit_code: number;
  stdout: string;
  stderr: string;
}

/**
 * Runtime operations for agent-server conversations.
 *
 * Requests go through the API gateway with the SDK's typed clients,
 * authenticated by the account's session cookie.
 */
class AgentServerRuntimeService {
  static async executeCommand(
    conversationUrl: string | null | undefined,
    sessionApiKey: string | null | undefined,
    command: string,
    cwd?: string,
    timeout = 30,
    conversationId?: string,
  ): Promise<CommandResult> {
    // `RemoteWorkspace.executeCommand` forwards `timeout` (seconds) to the
    // agent-server as the command timeout AND sets the HTTP request timeout to
    // `(timeout + 10) * 1000` ms — a +10s buffer over the command timeout. We
    // deliberately do NOT pass `timeout` into `getAgentServerClientOptions`:
    // that option is the SDK HttpClient's default timeout in *milliseconds*,
    // so a seconds value (e.g. 30) would be read as 30 ms. The per-request
    // timeout the SDK sets on `executeCommand` overrides the client default
    // anyway, but passing a ms-mismatched default is a latent footgun if any
    // method on the client ever lacks a per-request timeout.
    const result = await new RemoteWorkspace(
      getAgentServerClientOptions({
        conversationUrl,
        sessionApiKey,
        conversationId,
      }),
    ).executeCommand(command, cwd, timeout);
    // The SDK already coerces these (`exit_code ?? 0`, `stdout || ''`,
    // `stderr || ''`); keep a defensive fallback so a contract drift in the
    // client can never surface `undefined` to callers.
    return {
      exit_code: result.exit_code ?? -1,
      stdout: result.stdout ?? "",
      stderr: result.stderr ?? "",
    };
  }

  static async downloadFile(
    conversationUrl: string | null | undefined,
    sessionApiKey: string | null | undefined,
    path: string,
  ): Promise<ArrayBuffer> {
    return new FileClient(
      getAgentServerClientOptions({ conversationUrl, sessionApiKey }),
    ).downloadFile(path);
  }
}

export default AgentServerRuntimeService;
