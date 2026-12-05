import { ACPClient } from "@nexus/client/clients";
import type { ACPModelDiscovery } from "@nexus/client";
import { buildCustomSecrets } from "../agent-server-adapter";
import { getAgentServerClientOptions } from "../agent-server-client-options";

class AcpService {
  /**
   * Ask the agent-server which models ``server`` offers and which one it picks
   * by default, given the saved secrets named in ``secretNames``.
   */
  static async discoverModels(
    server: string,
    secretNames: readonly string[],
  ): Promise<ACPModelDiscovery> {
    const { host, apiKey } = getAgentServerClientOptions();
    return new ACPClient({ host, apiKey }).discoverModels({
      agent_settings: { agent_kind: "acp", acp_server: server },
      secrets: buildCustomSecrets(secretNames.map((name) => ({ name }))),
    });
  }
}

export default AcpService;
