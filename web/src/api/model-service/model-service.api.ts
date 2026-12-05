import { HttpError } from "@nexus/client";
import { AgentServerClient } from "@nexus/client/clients";
import { getAgentServerClientOptions } from "../agent-server-client-options";

export type ModelAdapter = "claude-code" | "codex";
export type ModelSource = "personal" | "default" | "none";

export interface AdapterStatus {
  agent_kind: ModelAdapter;
  source: ModelSource;
  base_url: string | null;
  model: string | null;
  models: string[];
  subscription: boolean;
  unreadable: boolean;
}

/** The secret names each adapter reads its own key and endpoint from, as the API resolves them. */
export const ADAPTER_SECRETS: Record<
  ModelAdapter,
  { key: string; baseUrl: string }
> = {
  "claude-code": { key: "ANTHROPIC_API_KEY", baseUrl: "ANTHROPIC_BASE_URL" },
  codex: { key: "OPENAI_API_KEY", baseUrl: "OPENAI_BASE_URL" },
};

/** Where the page keeps each adapter's chosen model in the account's settings. */
export const MODEL_BY_AGENT_KEY = "model_by_agent";

const client = () => new AgentServerClient(getAgentServerClientOptions());

/**
 * The account's own model credentials. A key and an endpoint are secrets of the account, a chosen
 * model is a setting; the API reads both when it starts a conversation and falls back to the
 * platform's default when the account has no key of its own.
 */
class ModelService {
  static status(): Promise<AdapterStatus[]> {
    return client().get<AdapterStatus[]>("/api/model-endpoints/status");
  }

  static saveSecret(name: string, value: string): Promise<unknown> {
    return client().put("/api/settings/secrets", { name, value });
  }

  /** Removes a secret; one that is not there already is as good as removed. */
  static async deleteSecret(name: string): Promise<void> {
    try {
      await client().delete(
        `/api/settings/secrets/${encodeURIComponent(name)}`,
      );
    } catch (error) {
      if (!(error instanceof HttpError && error.status === 404)) throw error;
    }
  }

  /** Sets the model for one adapter; an empty text clears it so the adapter picks its own. */
  static saveModel(agent: ModelAdapter, model: string): Promise<unknown> {
    return client().patch("/api/settings", {
      misc_settings_diff: { [MODEL_BY_AGENT_KEY]: { [agent]: model } },
    });
  }
}

export default ModelService;
