import { AgentServerClient } from "@nexus/client/clients";
import { getAgentServerClientOptions } from "../agent-server-client-options";

export type McpTransport = "stdio" | "http" | "sse";
export type McpScope = "global" | "user";

/** The mask the API shows for every secret value; sent back, it means "keep what is stored". */
export const MCP_SECRET_MASK = "**********";

export interface McpBinding {
  id: number;
  mcp_server_id: number;
  scope: McpScope | "project";
  name: string;
  enabled: boolean;
}

export interface McpServer {
  id: number;
  name: string;
  transport: McpTransport;
  description: string | null;
  command: string | null;
  args: string[];
  url: string | null;
  timeout: number | null;
  secrets: { env?: Record<string, string>; headers?: Record<string, string> };
  created_by: number;
  bindings: McpBinding[];
}

export interface McpServerInput {
  name: string;
  transport: McpTransport;
  scope: McpScope;
  command?: string;
  args?: string[];
  url?: string;
  timeout?: number;
  env?: Record<string, string>;
  headers?: Record<string, string>;
}

/** A change to a stored server: a null secret value deletes that name, the mask keeps it. */
export interface McpServerPatch {
  name?: string;
  command?: string;
  args?: string[];
  url?: string;
  timeout?: number;
  env?: Record<string, string | null>;
  headers?: Record<string, string | null>;
}

export interface McpTestOutcome {
  ok: boolean;
  tools?: string[];
  error_kind?: string;
  error?: string;
}

const BASE = "/api/mcp/servers";
const BINDINGS = "/api/mcp/bindings";

const client = () => new AgentServerClient(getAgentServerClientOptions());

/** The MCP server registry of Nexus: servers once, put in force by bindings. */
class McpRegistryService {
  static list(): Promise<McpServer[]> {
    return client().get<McpServer[]>(BASE);
  }

  static create(input: McpServerInput): Promise<McpServer> {
    return client().post<McpServer>(BASE, input);
  }

  static update(id: number, patch: McpServerPatch): Promise<McpServer> {
    return client().patch<McpServer>(`${BASE}/${id}`, patch);
  }

  static remove(id: number): Promise<void> {
    return client().delete<void>(`${BASE}/${id}`);
  }

  static setEnabled(bindingId: number, enabled: boolean): Promise<McpBinding> {
    return client().patch<McpBinding>(`${BINDINGS}/${bindingId}`, { enabled });
  }

  /** Tests a stored server from the API's side, where its secrets are opened; only remote servers can be tested. */
  static test(id: number): Promise<McpTestOutcome> {
    return client().post<McpTestOutcome>(`${BASE}/${id}/test`);
  }
}

export default McpRegistryService;
