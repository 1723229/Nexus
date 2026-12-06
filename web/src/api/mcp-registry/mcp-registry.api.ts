import { AgentServerClient } from "@nexus/client/clients";
import { getAgentServerClientOptions } from "../agent-server-client-options";

export type McpTransport = "stdio" | "http" | "sse";
export type McpScope = "global" | "user";

/** The mask the API shows for every secret value; sent back, it means "keep what is stored". */
export const MCP_SECRET_MASK = "**********";

export interface McpBinding {
  id: number;
  mcp_server_id: number;
  scope: McpScope;
  name: string;
  enabled: boolean;
}

export interface OAuthClient {
  client_id: string;
  authorization_endpoint: string;
  token_endpoint: string;
  revocation_endpoint?: string;
  scope?: string;
}
export interface AuthorizationState {
  retry_revocation?: boolean;
  discovery?: {
    checked_at: string;
    duration_ms: number;
    image: string | null;
    ok: boolean;
    tools: string[];
    error_kind: string | null;
  } | null;
  state:
    | "disconnected"
    | "configured"
    | "authorizing"
    | "connected"
    | "expired"
    | "revoked";
  has_staged: boolean;
  expires_at: string | null;
}
export interface McpServer {
  version_id?: number;
  oauth?: OAuthClient | null;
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
  oauth?: OAuthClient;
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
  oauth?: OAuthClient | null;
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
const BINDINGS = "/api/mcp/servers/bindings";

const client = () => new AgentServerClient(getAgentServerClientOptions());

/** The MCP server registry of Nexus: servers once, put in force by bindings. */
class McpRegistryService {
  static list(): Promise<McpServer[]> {
    return client().get<McpServer[]>(BASE);
  }

  static create(input: McpServerInput): Promise<McpServer> {
    return client().post<McpServer>(BASE, input);
  }

  static bindPersonal(id: number, enabled: boolean): Promise<McpServer> {
    return client().post(`${BASE}/${id}/bindings`, { scope: "user", enabled });
  }

  static inherit(binding: number): Promise<void> {
    return client().delete(`${BINDINGS}/${binding}`);
  }

  static versions(id: number): Promise<
    {
      id: number;
      version: number;
      config: Record<string, unknown>;
      transport: McpTransport;
    }[]
  > {
    return client().get(`${BASE}/${id}/versions`);
  }

  static authorization(
    id: number,
    version: number,
  ): Promise<AuthorizationState> {
    return client().get(`${BASE}/${id}/versions/${version}/authorization`);
  }

  static stage(
    id: number,
    version: number,
    values: Pick<McpServerPatch, "env" | "headers">,
  ): Promise<AuthorizationState> {
    return client().put(
      `${BASE}/${id}/versions/${version}/credentials`,
      values,
    );
  }

  static activate(id: number, version: number): Promise<AuthorizationState> {
    return client().post(
      `${BASE}/${id}/versions/${version}/credentials/activate`,
    );
  }

  static connect(
    id: number,
    version: number,
  ): Promise<{ authorization_url: string }> {
    return client().post(`${BASE}/${id}/versions/${version}/oauth/start`);
  }

  static revoke(id: number, version: number): Promise<void> {
    return client().delete(`${BASE}/${id}/versions/${version}/authorization`);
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

  /** List tools using the stored configuration and this account’s active authorization. */
  static test(id: number): Promise<McpTestOutcome> {
    return client().post<McpTestOutcome>(`${BASE}/${id}/test`);
  }
}

export default McpRegistryService;
