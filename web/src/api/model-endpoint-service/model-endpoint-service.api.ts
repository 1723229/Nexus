import { AgentServerClient } from "@nexus/client/clients";
import { getAgentServerClientOptions } from "../agent-server-client-options";

export type EndpointAgent = "claude-code" | "codex";

export interface ModelEndpoint {
  id: number;
  agent_kind: EndpointAgent;
  name: string;
  base_url: string;
  api_key_masked: string;
  default_model: string | null;
  models: string[];
  enabled: boolean;
  is_default: boolean;
}

export interface ModelEndpointInput {
  agent_kind: EndpointAgent;
  name: string;
  api_key: string;
  base_url: string;
  default_model: string | null;
  models: string[];
  enabled: boolean;
  is_default: boolean;
}

export type ModelEndpointPatch = Partial<
  Omit<ModelEndpointInput, "agent_kind">
>;

const BASE = "/api/model-endpoints";

const client = () => new AgentServerClient(getAgentServerClientOptions());

/** The platform's model endpoints, which an administrator manages; accounts without a key of their own run on the default. */
class ModelEndpointService {
  static list(): Promise<ModelEndpoint[]> {
    return client().get<ModelEndpoint[]>(BASE);
  }

  static create(input: ModelEndpointInput): Promise<ModelEndpoint> {
    return client().post<ModelEndpoint>(BASE, input);
  }

  static update(id: number, patch: ModelEndpointPatch): Promise<ModelEndpoint> {
    return client().patch<ModelEndpoint>(`${BASE}/${id}`, patch);
  }

  static async remove(id: number): Promise<void> {
    await client().delete(`${BASE}/${id}`);
  }
}

export default ModelEndpointService;
