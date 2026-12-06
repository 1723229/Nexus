import { http, HttpResponse } from "msw";
import { DEFAULT_SETTINGS } from "#/services/settings";
import { Settings } from "#/types/settings";
import {
  OPENAI_SUBSCRIPTION_DEVICE_POLL_PATH,
  OPENAI_SUBSCRIPTION_DEVICE_START_PATH,
  OPENAI_SUBSCRIPTION_LOGOUT_PATH,
  OPENAI_SUBSCRIPTION_MODELS_PATH,
  OPENAI_SUBSCRIPTION_STATUS_PATH,
  OPENAI_SUBSCRIPTION_VENDOR,
} from "#/constants/llm-subscription";

const DEFAULT_AGENT_SETTINGS = DEFAULT_SETTINGS.agent_settings ?? {};
const llmDefaults = (DEFAULT_AGENT_SETTINGS as Record<string, unknown>).llm as
  Record<string, unknown> | undefined;
const DEFAULT_MODEL =
  typeof llmDefaults?.model === "string"
    ? llmDefaults.model
    : "nexus/claude-opus-4-5-20251101";

const MOCK_AGENT_SETTINGS_SCHEMA: NonNullable<
  Settings["agent_settings_schema"]
> = {
  model_name: "AgentSettings",
  sections: [
    {
      key: "general",
      label: "General",
      fields: [
        {
          key: "tool_concurrency_limit",
          label: "Parallel tool calls",
          description:
            "Maximum number of tool calls to execute concurrently per agent step. 1 = sequential (default).",
          section: "general",
          section_label: "General",
          value_type: "integer",
          default: 1,
          choices: [],
          depends_on: [],
          prominence: "major",
          secret: false,
          required: false,
        },
      ],
    },
    {
      key: "llm",
      label: "LLM",
      fields: [
        {
          key: "llm.model",
          label: "Model",
          description: "Select the model to use for this conversation.",
          section: "llm",
          section_label: "LLM",
          value_type: "string",
          default: DEFAULT_MODEL,
          choices: [],
          depends_on: [],
          prominence: "critical",
          secret: false,
          required: true,
        },
        {
          key: "llm.api_key",
          label: "API Key",
          description:
            "Provide the API key used to authenticate requests for the selected model.",

          section: "llm",
          section_label: "LLM",
          value_type: "string",
          default: null,
          choices: [],
          depends_on: [],
          prominence: "critical",
          secret: true,
          required: false,
        },
        {
          key: "llm.base_url",
          description:
            "Override the model provider's default API base URL when needed.",

          label: "Base URL",
          section: "llm",
          section_label: "LLM",
          value_type: "string",
          default: null,
          choices: [],
          depends_on: [],
          prominence: "critical",
          secret: false,
          required: false,
        },
        {
          key: "llm.temperature",
          label: "Temperature",
          description: "Adjust randomness for non-deterministic model outputs.",
          section: "llm",
          section_label: "LLM",
          value_type: "number",
          default: null,
          choices: [],
          depends_on: [],
          prominence: "minor",
          secret: false,
          required: false,
        },
      ],
    },
    {
      key: "verification",
      label: "Verification",
      fields: [
        {
          key: "verification.critic_enabled",
          label: "Enable Critic",
          description:
            "Enable an additional critic pass to review the agent's work.",
          section: "verification",
          section_label: "Verification",
          value_type: "boolean",
          default: false,
          choices: [],
          depends_on: [],
          prominence: "critical",
          secret: false,
          required: false,
        },
        {
          key: "verification.critic_mode",
          label: "Critic Mode",
          description: "Choose when the critic should review and intervene.",
          section: "verification",
          section_label: "Verification",
          value_type: "string",
          default: "finish_and_message",
          choices: [
            {
              label: "finish_and_message",
              value: "finish_and_message",
            },
            { label: "all_actions", value: "all_actions" },
          ],
          depends_on: ["verification.critic_enabled"],
          prominence: "major",
          secret: false,
          required: false,
        },
        {
          key: "verification.enable_iterative_refinement",
          label: "Enable Iterative Refinement",
          description:
            "Let the critic send the agent back to refine its work when issues are found.",
          section: "verification",
          section_label: "Verification",
          value_type: "boolean",
          default: false,
          choices: [],
          depends_on: ["verification.critic_enabled"],
          prominence: "critical",
          secret: false,
          required: false,
        },
        // Sits below the two critical-prominence toggles.
        {
          key: "verification.critic_api_key",
          label: "Critic API Key",
          description:
            "If Nexus is selected as your active LLM provider, leave this empty; the critic reuses the Nexus Provider LLM Key.",
          section: "verification",
          section_label: "Verification",
          value_type: "string",
          default: null,
          choices: [],
          depends_on: ["verification.critic_enabled"],
          prominence: "critical",
          secret: true,
          required: false,
        },
        {
          key: "verification.critic_threshold",
          label: "Critic Threshold",
          description:
            "Critic success threshold used for iterative refinement.",
          section: "verification",
          section_label: "Verification",
          value_type: "number",
          default: 0.6,
          choices: [],
          depends_on: [
            "verification.critic_enabled",
            "verification.enable_iterative_refinement",
          ],
          prominence: "minor",
          secret: false,
          required: false,
        },
        {
          key: "verification.max_refinement_iterations",
          label: "Max Refinement Iterations",
          description:
            "Maximum number of refinement attempts after critic feedback.",
          section: "verification",
          section_label: "Verification",
          value_type: "integer",
          default: 3,
          choices: [],
          depends_on: [
            "verification.critic_enabled",
            "verification.enable_iterative_refinement",
          ],
          prominence: "minor",
          secret: false,
          required: false,
        },
        {
          key: "verification.critic_server_url",
          label: "Critic Server URL",
          description: "Override the critic service URL.",
          section: "verification",
          section_label: "Verification",
          value_type: "string",
          default: null,
          choices: [],
          depends_on: ["verification.critic_enabled"],
          prominence: "minor",
          secret: false,
          required: false,
        },
        {
          key: "verification.critic_model_name",
          label: "Critic Model Name",
          description: "Override the critic model name.",
          section: "verification",
          section_label: "Verification",
          value_type: "string",
          default: null,
          choices: [],
          depends_on: ["verification.critic_enabled"],
          prominence: "minor",
          secret: false,
          required: false,
        },
      ],
    },
    {
      key: "condenser",
      label: "Condenser",
      fields: [
        {
          description:
            "Enable the default LLM-based condenser to summarize long conversation histories.",
          key: "condenser.enable_default_condenser",
          label: "Enable default condenser",
          section: "condenser",
          section_label: "Condenser",
          value_type: "boolean",
          default: true,
          choices: [],
          depends_on: [],
          prominence: "critical",
          secret: false,
          required: true,
        },
        {
          description:
            "Maximum number of tokens the condenser keeps after summarization. Leave blank for unlimited.",
          key: "condenser.condenser_max_size",
          label: "Condenser max size",
          section: "condenser",
          section_label: "Condenser",
          value_type: "integer",
          default: null,
          choices: [],
          depends_on: [],
          prominence: "major",
          secret: false,
          required: false,
        },
      ],
    },
    {
      // Curated agent_context section (SDK fields_opt_in): only load_memory
      // is exposed, never the raw AgentContext model. ``label`` mirrors the
      // server's literal string ("Memory"); the GUI names the page itself via
      // the SCHEMA$AGENT_CONTEXT$SECTION_LABEL translation, which wins.
      key: "agent_context",
      label: "Memory",
      fields: [
        {
          description:
            "The agent keeps notes under .nexus/memory/ and loads them at the start of each new conversation, learning your codebase and preferences over time.",
          key: "agent_context.load_memory",
          label: "Persistent memory",
          section: "agent_context",
          section_label: "Memory",
          value_type: "boolean",
          default: false,
          choices: [],
          depends_on: [],
          prominence: "major",
          secret: false,
          required: false,
        },
      ],
    },
  ],
};

const MOCK_CONVERSATION_SETTINGS_SCHEMA: NonNullable<
  Settings["conversation_settings_schema"]
> = {
  model_name: "ConversationSettings",
  sections: [
    {
      key: "general",
      label: "General",
      fields: [
        {
          key: "max_iterations",
          label: "Max iterations",
          section: "general",
          description:
            "Maximum number of agent steps allowed before the conversation stops.",

          section_label: "General",
          value_type: "integer",
          default: 500,
          choices: [],
          depends_on: [],
          prominence: "major",
          secret: false,
          required: true,
        },
      ],
    },
    {
      key: "verification",
      label: "Verification",
      fields: [
        {
          key: "confirmation_mode",
          label: "Confirmation mode",
          description:
            "Pause for confirmation before the agent performs high-risk actions.",

          section: "verification",
          section_label: "Verification",
          value_type: "boolean",
          default: false,
          choices: [],
          depends_on: [],
          prominence: "major",
          secret: false,
          required: true,
        },
        {
          key: "security_analyzer",
          label: "Security analyzer",
          description:
            "Choose how Nexus should analyze actions before asking for confirmation.",

          section: "verification",
          section_label: "Verification",
          value_type: "string",
          default: "llm",
          choices: [
            { label: "llm", value: "llm" },
            { label: "none", value: "none" },
          ],
          depends_on: ["confirmation_mode"],
          prominence: "major",
          secret: false,
          required: false,
        },
      ],
    },
    {
      key: "runtime",
      label: "Runtime",
      fields: [
        {
          key: "default_runtime",
          label: "Default runtime",
          description: "Where new conversations run.",
          section: "runtime",
          section_label: "Runtime",
          value_type: "string",
          default: "local",
          choices: [
            { label: "local", value: "local" },
            { label: "worktree", value: "worktree" },
            { label: "docker", value: "docker" },
          ],
          depends_on: [],
          prominence: "major",
          secret: false,
          required: false,
        },
        {
          key: "worktree_base",
          label: "Create worktrees from",
          description: "Ref a new conversation worktree branches from.",
          section: "runtime",
          section_label: "Runtime",
          value_type: "string",
          default: "default_branch",
          choices: [
            { label: "default_branch", value: "default_branch" },
            { label: "head", value: "head" },
            { label: "ref", value: "ref" },
          ],
          depends_on: ["default_runtime=worktree"],
          prominence: "major",
          secret: false,
          required: false,
        },
        {
          key: "worktree_base_ref",
          label: "Ref",
          description: "Branch, tag or commit new worktrees branch from.",
          section: "runtime",
          section_label: "Runtime",
          value_type: "string",
          default: null,
          choices: [],
          depends_on: ["default_runtime=worktree", "worktree_base=ref"],
          prominence: "major",
          secret: false,
          required: false,
        },
        {
          key: "worktree_branch_prefix",
          label: "Branch name prefix",
          description: "Start of each worktree's branch name.",
          section: "runtime",
          section_label: "Runtime",
          value_type: "string",
          default: "nexus/",
          choices: [],
          depends_on: ["default_runtime=worktree"],
          prominence: "major",
          secret: false,
          required: false,
        },
        {
          key: "container_memory",
          label: "Container memory limit",
          description: "Memory limit for a Docker conversation's container.",
          section: "runtime",
          section_label: "Runtime",
          value_type: "string",
          default: null,
          choices: [],
          depends_on: ["default_runtime=docker"],
          prominence: "major",
          secret: false,
          required: false,
        },
        {
          key: "container_cpus",
          label: "Container CPU limit",
          description: "CPUs a Docker conversation's container may use.",
          section: "runtime",
          section_label: "Runtime",
          value_type: "number",
          default: null,
          choices: [],
          depends_on: ["default_runtime=docker"],
          prominence: "major",
          secret: false,
          required: false,
        },
        {
          key: "container_browser",
          label: "Browser in containers",
          description: "Run a browser in Docker conversation containers.",
          section: "runtime",
          section_label: "Runtime",
          value_type: "boolean",
          default: true,
          choices: [],
          depends_on: ["default_runtime=docker"],
          prominence: "major",
          secret: false,
          required: false,
        },
      ],
    },
  ],
};

export const MOCK_DEFAULT_USER_SETTINGS: Settings = {
  ...DEFAULT_SETTINGS,
  provider_tokens_set: {},
  agent_settings_schema: MOCK_AGENT_SETTINGS_SCHEMA,
  agent_settings: {
    ...DEFAULT_AGENT_SETTINGS,
    verification: {
      critic_enabled: false,
      enable_iterative_refinement: false,
    },
    llm: {
      ...(llmDefaults ?? {}),
      api_key: null,
      model: DEFAULT_MODEL,
    },
    condenser: {
      enable_default_condenser: true,
      condenser_max_size: null,
    },
    tool_concurrency_limit: 1,
  },
  conversation_settings_schema: MOCK_CONVERSATION_SETTINGS_SCHEMA,
  conversation_settings: {
    ...(DEFAULT_SETTINGS.conversation_settings ?? {}),
  },
};

let memoryEnabled = false;
let appPreferences: Record<string, unknown> = {};
let mockOpenAISubscriptionConnected = false;

export const resetTestHandlersMockSettings = () => {
  memoryEnabled = false;
  appPreferences = {};
  mockOpenAISubscriptionConnected = false;
};

function preferences() {
  return {
    agent_settings: { agent_context: { load_memory: memoryEnabled } },
    conversation_settings: {},
    misc_settings: { app_preferences: appPreferences },
  };
}

// Mock model data used by provider/model endpoints
const MOCK_MODELS = [
  "anthropic/claude-3.5",
  "anthropic/claude-sonnet-4-20250514",
  "anthropic/claude-sonnet-4-5-20250929",
  "anthropic/claude-haiku-4-5-20251001",
  "anthropic/claude-opus-4-5-20251101",
  "anthropic/claude-opus-4-8",
  "openai/gpt-3.5-turbo",
  "openai/gpt-5.5",
  "openai/gpt-4o",
  "openai/gpt-4o-mini",
  "nexus/claude-sonnet-4-20250514",
  "nexus/claude-sonnet-4-5-20250929",
  "nexus/claude-haiku-4-5-20251001",
  "nexus/claude-opus-4-5-20251101",
  "openai/gpt-5.6-sol",
  "openai/gpt-6-astra",
  "nexus/deepseek-v4-flash",
  "nexus/glm-5.2",
  "sambanova/Meta-Llama-3.1-8B-Instruct",
];

const MOCK_OPENAI_SUBSCRIPTION_MODELS = ["gpt-5.2", "gpt-5.3-codex"];

const MOCK_VERIFIED_MODELS = new Set([
  "anthropic/claude-opus-4-5-20251101",
  "anthropic/claude-opus-4-8",
  "anthropic/claude-sonnet-4-5-20250929",
  "openai/gpt-5.5",
  "nexus/claude-opus-4-5-20251101",
  "nexus/claude-sonnet-4-5-20250929",
  "openai/gpt-5.6-sol",
  "openai/gpt-6-astra",
  "nexus/deepseek-v4-flash",
  "nexus/glm-5.2",
]);

const MOCK_VERIFIED_PROVIDERS = [
  "nexus",
  "anthropic",
  "openai",
  "mistral",
  "gemini",
  "deepseek",
  "moonshot",
  "minimax",
];

const MOCK_MODEL_PROVIDERS = Array.from(
  new Set(
    MOCK_MODELS.map((model) => model.split("/")[0]).filter(
      (provider): provider is string => Boolean(provider),
    ),
  ),
);

const MOCK_VERIFIED_MODELS_BY_PROVIDER = MOCK_MODELS.reduce<
  Record<string, string[]>
>((acc, model) => {
  if (!MOCK_VERIFIED_MODELS.has(model)) return acc;

  const [provider, ...rest] = model.split("/");
  if (!provider || rest.length === 0) return acc;

  acc[provider] ??= [];
  acc[provider].push(rest.join("/"));
  return acc;
}, {});

// Matches the pinned `@nexus/client`, so mock mode models a
// server that actually ships this schema.
const MOCK_AGENT_SERVER_VERSION = "1.63.1";

// --- Handlers for options/config/settings ---
// Uses wildcard "*" prefix to match both relative paths and absolute URLs
// (e.g., http://127.0.0.1:8000/api/...) since the code uses absolute URLs
// when VITE_BACKEND_BASE_URL is configured.

export const SETTINGS_HANDLERS = [
  http.get("*/server_info", async () =>
    HttpResponse.json({
      uptime: 0,
      idle_time: 0,
      version: MOCK_AGENT_SERVER_VERSION,
      usable_tools: [
        "terminal",
        "file_editor",
        "task_tracker",
        "browser_tool_set",
      ],
      agents: ["CodeActAgent"],
      default_agent: "CodeActAgent",
      models: MOCK_MODELS,
      security_analyzers: ["llm", "none"],
    }),
  ),

  http.get("*/api/llm/models", async () =>
    HttpResponse.json({ models: MOCK_MODELS }),
  ),

  http.get("*/api/llm/models/verified", async () =>
    HttpResponse.json({ models: MOCK_VERIFIED_MODELS_BY_PROVIDER }),
  ),

  http.get("*/api/llm/providers", async () =>
    HttpResponse.json({ providers: MOCK_MODEL_PROVIDERS }),
  ),

  http.get(`*${OPENAI_SUBSCRIPTION_MODELS_PATH}`, async () =>
    HttpResponse.json({
      vendor: OPENAI_SUBSCRIPTION_VENDOR,
      models: MOCK_OPENAI_SUBSCRIPTION_MODELS,
    }),
  ),

  http.get(`*${OPENAI_SUBSCRIPTION_STATUS_PATH}`, async () =>
    HttpResponse.json({
      connected: mockOpenAISubscriptionConnected,
      account_email: mockOpenAISubscriptionConnected
        ? "mock-chatgpt@example.com"
        : null,
      expires_at: null,
    }),
  ),

  http.post(`*${OPENAI_SUBSCRIPTION_DEVICE_START_PATH}`, async () =>
    HttpResponse.json({
      device_code: "mock-device-code",
      user_code: "MOCK-CODE",
      verification_uri: "https://auth.openai.com/activate",
      verification_uri_complete:
        "https://auth.openai.com/activate?user_code=MOCK-CODE",
      interval: 1,
      expires_in: 900,
    }),
  ),

  http.post(`*${OPENAI_SUBSCRIPTION_DEVICE_POLL_PATH}`, async () => {
    mockOpenAISubscriptionConnected = true;
    return HttpResponse.json({
      connected: true,
      account_email: "mock-chatgpt@example.com",
      expires_at: null,
    });
  }),

  http.post(`*${OPENAI_SUBSCRIPTION_LOGOUT_PATH}`, async () => {
    mockOpenAISubscriptionConnected = false;
    return HttpResponse.json({ connected: false });
  }),

  // V0 (legacy) models endpoint – still used for default_model
  http.get("*/api/options/models", async () =>
    HttpResponse.json({
      models: MOCK_MODELS,
      verified_models: [
        "claude-opus-4-5-20251101",
        "claude-sonnet-4-5-20250929",
      ],
      verified_providers: MOCK_VERIFIED_PROVIDERS,
      default_model: "openai/gpt-5.6-sol",
    }),
  ),

  http.get("*/api/options/security-analyzers", async () =>
    HttpResponse.json(["llm", "none"]),
  ),

  http.get("*/slack/status", () => HttpResponse.json({ connected: false })),

  http.get(
    "*/integration/jira/workspaces/link",
    () => new HttpResponse(null, { status: 404 }),
  ),

  http.get("*/api/settings/conversation-schema", () =>
    HttpResponse.json({ model_name: "Preferences", sections: [] }),
  ),
  http.get("*/api/settings/agent-schema", () =>
    HttpResponse.json({
      model_name: "Preferences",
      sections: MOCK_AGENT_SETTINGS_SCHEMA.sections
        .filter((section) => section.key === "agent_context")
        .map((section) => ({
          ...section,
          fields: section.fields.filter(
            (field) => field.key === "agent_context.load_memory",
          ),
        })),
    }),
  ),
  http.get("*/api/settings", ({ request }) =>
    new URL(request.url).pathname === "/api/settings"
      ? HttpResponse.json(preferences())
      : undefined,
  ),
  http.patch("*/api/settings", async ({ request }) => {
    if (new URL(request.url).pathname !== "/api/settings") return undefined;
    const body = (await request.json()) as {
      agent_settings_diff?: { agent_context?: { load_memory?: boolean } };
      misc_settings_diff?: { app_preferences?: Record<string, unknown> };
    } | null;
    const invalid = () =>
      HttpResponse.json({ detail: "Unsupported preference." }, { status: 422 });
    if (
      !body ||
      !Object.keys(body).length ||
      Object.keys(body).some(
        (key) => !["agent_settings_diff", "misc_settings_diff"].includes(key),
      )
    )
      return invalid();
    const agent = body.agent_settings_diff,
      misc = body.misc_settings_diff;
    if (
      agent !== undefined &&
      (!agent ||
        Object.keys(agent).length !== 1 ||
        typeof agent.agent_context?.load_memory !== "boolean" ||
        Object.keys(agent.agent_context).length !== 1)
    )
      return invalid();
    if (
      misc !== undefined &&
      (!misc ||
        Object.keys(misc).some((key) => key !== "app_preferences") ||
        (misc.app_preferences !== undefined &&
          (!misc.app_preferences ||
            Array.isArray(misc.app_preferences) ||
            typeof misc.app_preferences !== "object")))
    )
      return invalid();
    const updates = misc?.app_preferences ?? {};
    if (
      Object.keys(updates).some(
        (key) =>
          ![
            "language",
            "user_consents_to_analytics",
            "enable_sound_notifications",
            "git_user_name",
            "git_user_email",
            "workspace_file_discovery",
            "home_pinned_automations",
          ].includes(key),
      )
    )
      return invalid();
    memoryEnabled = agent?.agent_context?.load_memory ?? memoryEnabled;
    appPreferences = { ...appPreferences, ...updates };
    return HttpResponse.json(preferences());
  }),
];
