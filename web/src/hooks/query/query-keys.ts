/**
 * Centralized query keys and cache configuration for TanStack Query.
 * Using constants ensures type safety and prevents typos.
 */

import { SettingsScope } from "#/types/settings";

export const QUERY_KEYS = {
  /** Web client configuration from the server */
  WEB_CLIENT_CONFIG: ["web-client-config"] as const,
  /** Same-origin Nexus app cookie authentication status */
  MAIN_APP_COOKIE_AUTH: ["main-app-cookie-auth"] as const,
} as const;

export const SETTINGS_QUERY_KEYS = {
  all: ["settings"] as const,
  byScope: (scope: SettingsScope) => ["settings", scope] as const,
  personal: () => ["settings", "personal"] as const,
} as const;

export const LLM_PROFILES_QUERY_KEYS = {
  all: ["llm-profiles"] as const,
} as const;

export const META_PROFILES_QUERY_KEYS = {
  all: ["meta-profiles"] as const,
} as const;

export const ACP_MODEL_DISCOVERY_QUERY_KEYS = {
  all: ["acp-model-discovery"] as const,
} as const;

export const AGENT_PROFILES_QUERY_KEYS = {
  all: ["agent-profiles"] as const,
  // Nested under `all` so profile mutations invalidate cached details too.
  detail: (backendId: string, name: string) =>
    ["agent-profiles", backendId, "detail", name] as const,
} as const;

export const TOOL_CATALOG_QUERY_KEYS = {
  all: ["tool-catalog"] as const,
} as const;

export const SKILL_CATALOG_QUERY_KEYS = {
  all: ["skill-catalog"] as const,
} as const;

export const PROVIDER_CONNECTIONS_QUERY_KEYS = {
  all: ["provider-connections"] as const,
} as const;

/** Fail fast when older backends lack the profile endpoint. */
export const AGENT_PROFILES_RETRY_OPTIONS = {
  retry: false,
} as const;

export const LLM_SUBSCRIPTION_QUERY_KEYS = {
  all: ["llm-subscription"] as const,
  openaiStatus: ["llm-subscription", "openai", "status"] as const,
  openaiModels: ["llm-subscription", "openai", "models"] as const,
} as const;

export const LOCAL_WORKSPACES_QUERY_KEYS = {
  all: ["local-workspaces"] as const,
} as const;

export const PLUGINS_QUERY_KEYS = {
  /** Dynamic marketplace catalog (used by `use-plugins-marketplace`). */
  marketplace: ["plugins-marketplace"] as const,
  /** Installed plugins from the local agent-server. */
  installed: ["plugins-installed"] as const,
  /** Locally-discovered ambient plugins (used by `use-local-plugins`). */
  local: ["plugins-local"] as const,
} as const;

export const SETUP_QUERY_KEYS = {
  /** What the deployment supports. The same answer for every setup entry. */
  capabilities: () => ["setup-capabilities"] as const,
} as const;

export const DEFAULT_CONVERSATION_PAGE_SIZE = 20;

export const CONVERSATION_QUERY_KEYS = {
  detail: (id: string | null, backendId: string) => [
    "user",
    "conversation",
    id,
    backendId,
  ],
  paginated: (
    limit: number,
    backendId: string,
    projectId: number | null = null,
  ) =>
    [
      "user",
      "conversations",
      "paginated",
      limit,
      backendId,
      projectId,
    ] as const,
  shared: (backendId: string) =>
    ["user", "conversations", "shared", backendId] as const,
} as const;

/** Cache configuration shared across all config-related queries */
export const CONFIG_CACHE_OPTIONS = {
  staleTime: 1000 * 60 * 5, // 5 minutes
  gcTime: 1000 * 60 * 15, // 15 minutes
} as const;
