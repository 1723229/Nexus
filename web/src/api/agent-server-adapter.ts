import { HOOK_EVENT_FIELDS, HookType } from "@nexus/client";
import type {
  ACPEffortOption,
  ACPModelInfo,
  ConversationRuntimeInfo,
  HookConfig,
} from "@nexus/client";
import { ExecutionStatus } from "#/types/agent-server/core";
import { isProvider } from "#/types/settings";
import { getAgentServerClientOptions } from "./agent-server-client-options";
import { getAgentServerWorkingDir } from "./agent-server-config";
import {
  GetHooksResponse,
  AppConversation,
  AppConversationPage,
  RuntimeConversationStats,
  SandboxStatus,
} from "./conversation-service/agent-server-conversation-service.types";
import { combineUsageMetrics } from "#/utils/conversation-metrics";
import {
  AUTOMATION_DRAFT_ID_TAG_KEY,
  AUTOMATION_EDIT_ID_TAG_KEY,
  AUTOMATION_MATERIALIZED_DRAFT_ID_TAG_KEY,
  AUTOMATION_SETUP_TAG_KEY,
} from "#/utils/automation-draft-tags";
import { getStoredConversationMetadata } from "./conversation-metadata-store";

export interface DirectConversationInfo {
  id: string;
  project_id?: number | null;
  can_write?: boolean;
  can_move?: boolean;
  runtime_managed?: boolean;
  model?: string | null;
  title?: string | null;
  fallback_title?: string | null;
  created_at: string;
  updated_at: string;
  execution_status?: string | null;
  max_budget_per_run?: number | null;
  /** Cloud-only sandbox lifecycle state. Omitted / null for local agent-server conversations. */
  sandbox_status?: string | null;
  /** Availability of the runtime that backs a local conversation. */
  runtime_info?: Pick<
    ConversationRuntimeInfo,
    "runtime_status" | "can_resume"
  > | null;
  metrics?: {
    accumulated_cost?: number | null;
    max_budget_per_task?: number | null;
    accumulated_token_usage?: {
      prompt_tokens?: number;
      completion_tokens?: number;
      cache_read_tokens?: number;
      cache_write_tokens?: number;
      context_window?: number;
      per_turn_token?: number;
    } | null;
  } | null;
  /**
   * Raw per-usage-id LLM stats from the agent-server. Search/list responses
   * often carry real usage here even when `metrics` above comes back unset;
   * {@link toAppConversation} combines this as a fallback in that case.
   */
  stats?: RuntimeConversationStats | null;
  current_model_id?: string | null;
  supports_acp_compaction?: boolean;
  current_model_name?: string | null;
  available_models?: ACPModelInfo[] | null;
  current_effort?: string | null;
  available_efforts?: ACPEffortOption[] | null;
  workspace?: {
    working_dir?: string | null;
  } | null;
  /**
   * Arbitrary string-keyed conversation tags surfaced by the agent-server
   * (see ``ConversationInfo.tags``). Canvas only consumes one key today —
   * ``ACP_SERVER_TAG_KEY`` ("acpserver") — but the field is typed as a
   * generic record so future readers don't need another wire-shape change.
   * Keys are constrained to ``^[a-z0-9]+$`` by the agent-server validator;
   * values are opaque strings.
   */
  tags?: Record<string, string> | null;
  /**
   * Server-owned, derived from the catalog's ``parent_conversation_id`` link
   * (agent-server >= 1.37.1, SDK #4188) — a conversation started with a
   * parent is discoverable here on any browser, which is what makes the
   * local planner's relationship server state rather than a browser-local
   * hint. Absent on older agent-servers and on the cloud wire shape.
   */
  sub_conversation_ids?: string[] | null;
  /**
   * Server-owned link to the conversation this one was launched from
   * (agent-server >= 1.37.1, SDK #4188). ``null``/absent for top-level
   * conversations, on older agent-servers, and on the cloud wire shape
   * (Cloud excludes child conversations from the list server-side).
   */
  parent_conversation_id?: string | null;
}

export function toConversationUrl(conversationId: string): string {
  // Local-format conversation URL — points at whichever local agent-server
  // is actually serving the conversation (the bundled one when the active
  // selection is cloud).
  const { host } = getAgentServerClientOptions();
  return `${host}/api/conversations/${conversationId}`;
}

export function toAppConversation(
  info: DirectConversationInfo,
): AppConversation {
  const metadata = getStoredConversationMetadata(info.id);
  return {
    id: info.id,
    created_by_user_id: null,
    selected_repository:
      metadata?.selected_repository ?? info.tags?.[REPOSITORY_TAG_KEY] ?? null,
    selected_branch:
      metadata?.selected_branch ?? info.tags?.[SELECTED_BRANCH_TAG_KEY] ?? null,
    git_provider:
      metadata?.git_provider ??
      (isProvider(info.tags?.[GIT_PROVIDER_TAG_KEY])
        ? info.tags[GIT_PROVIDER_TAG_KEY]
        : null),
    // Prefer the creating client's localStorage metadata; fall back to the
    // server-side workspace tag so local sidebar grouping survives on another
    // browser, device, or after cleared site data (#17386).
    selected_workspace:
      metadata?.selected_workspace ?? info.tags?.[WORKSPACE_TAG_KEY] ?? null,
    title: info.title?.trim() || null,
    fallback_title: info.fallback_title,
    trigger: null,
    pr_number: [],
    project_id: info.project_id,
    can_write: info.can_write,
    can_move: info.can_move,
    tags: info.tags ?? null,
    llm_model: info.model ?? null,
    metrics: info.metrics
      ? {
          accumulated_cost: info.metrics.accumulated_cost ?? null,
          max_budget_per_task: info.metrics.max_budget_per_task ?? null,
          accumulated_token_usage: info.metrics.accumulated_token_usage
            ? {
                prompt_tokens:
                  info.metrics.accumulated_token_usage.prompt_tokens ?? 0,
                completion_tokens:
                  info.metrics.accumulated_token_usage.completion_tokens ?? 0,
                cache_read_tokens:
                  info.metrics.accumulated_token_usage.cache_read_tokens ?? 0,
                cache_write_tokens:
                  info.metrics.accumulated_token_usage.cache_write_tokens ?? 0,
                context_window:
                  info.metrics.accumulated_token_usage.context_window ?? 0,
                per_turn_token:
                  info.metrics.accumulated_token_usage.per_turn_token ?? 0,
              }
            : null,
        }
      : combineUsageMetrics(info.stats),
    created_at: info.created_at,
    updated_at: info.updated_at,
    execution_status:
      (info.execution_status as AppConversation["execution_status"]) ??
      ExecutionStatus.IDLE,
    runtime_managed: info.runtime_managed,
    sandbox_status:
      info.runtime_info?.runtime_status === "missing" &&
      !info.runtime_info.can_resume
        ? "MISSING"
        : ((info.sandbox_status as SandboxStatus | null) ?? null),
    conversation_url: toConversationUrl(info.id),
    session_api_key: getAgentServerClientOptions().apiKey ?? null,
    sandbox_id: null,
    workspace: {
      working_dir: info.workspace?.working_dir ?? getAgentServerWorkingDir(),
    },
    public: false,
    sub_conversation_ids: info.sub_conversation_ids ?? [],
    parent_conversation_id: info.parent_conversation_id ?? null,
  };
}

export function toConversationPage(data: {
  items: DirectConversationInfo[];
  next_page_id?: string | null;
}): AppConversationPage {
  return {
    items: data.items.map(toAppConversation),
    next_page_id: data.next_page_id ?? null,
  };
}

export const ACP_SERVER_TAG_KEY = "acpserver";
export const CLIENT_SOURCE_TAG_KEY = "clientsource";
export const APP_SOURCE = "nexusweb";

/**
 * Server-side conversation tag that persists the home-page workspace selection
 * on the agent-server, so local sidebar grouping survives a different browser,
 * device, or cleared localStorage (the localStorage metadata store stays the
 * warm cache for the creating client). See #17386.
 *
 * The agent-server validates tag keys against `^[a-z0-9]+$` (SDK
 * `conversation/types.py`), so the key must stay lowercase alphanumeric with
 * no separators — an underscored key like `selected_workspace` would make the
 * create request 422. It is already in {@link RESERVED_CONVERSATION_TAG_KEYS},
 * so it never appears as an editable chip.
 */
export const WORKSPACE_TAG_KEY = "workspace";

/**
 * Build the workspace tag to stamp at conversation creation, normalizing the
 * path and returning an empty object when there is nothing to persist (so the
 * caller can skip adding a `tags` payload entirely).
 */
export function buildWorkspaceTags(
  selectedWorkspace?: string | null,
): Record<string, string> {
  const workspace = selectedWorkspace?.trim().replace(/\/+$/, "");
  return workspace ? { [WORKSPACE_TAG_KEY]: workspace } : {};
}

// Repository tags, read back like the workspace tag (#15598). Keys must match
// the agent-server's `^[a-z0-9]+$`.
export const REPOSITORY_TAG_KEY = "repository";
export const SELECTED_BRANCH_TAG_KEY = "selectedbranch";
export const GIT_PROVIDER_TAG_KEY = "gitprovider";

export const AUTOMATION_TRIGGER_TAG_KEY = "automationtrigger";
export const AUTOMATION_ID_TAG_KEY = "automationid";
export const AUTOMATION_NAME_TAG_KEY = "automationname";
export const AUTOMATION_RUN_ID_TAG_KEY = "automationrunid";

/**
 * Tag keys stamped on conversations created by automation runs (see the SDK's
 * `RemoteWorkspace.default_conversation_tags`). The presence of any of these
 * marks a conversation as automation-born.
 */
export const AUTOMATION_TAG_KEYS: readonly string[] = [
  AUTOMATION_TRIGGER_TAG_KEY,
  AUTOMATION_ID_TAG_KEY,
  AUTOMATION_NAME_TAG_KEY,
  AUTOMATION_RUN_ID_TAG_KEY,
];

/**
 * Conversation tag keys that must not appear as generic chips / hovercard
 * rows. Each is either already surfaced by a first-class UI source or is
 * internal routing data:
 * - ``acpserver`` → ACP provider chip
 * - ``clientsource`` → telemetry attribution
 * - ``title`` → conversation card heading
 * - git / repo / branch / workspace stamps → repo-branch metadata + directory
 *   footer / hovercard rows (``selected_repository``, ``selected_branch``,
 *   ``git_provider``, ``workspace.working_dir``)
 * - the automation family (``automationtrigger`` / ``automationid`` /
 *   ``automationname`` / ``automationrunid``) → provenance the SDK stamps at
 *   creation; the conversation panel's automation filter is its first-class
 *   UI source. The tag surface is user organization data, so machine stamps
 *   stay out of it — and users can't edit or spoof automation classification.
 * - ``localplannerparent`` → internal routing for the local planner; already
 *   surfaced by the hidden-from-list planner filter
 * - ``automationsetup`` → user-visible setup-mode marker so users can find
 *   setup conversations and filter by them
 * - ``automationdraftid`` / ``automationmaterializeddraftid`` → internal
 *   routing for resuming server-backed automation setup drafts (the last one
 *   links a resumed conversation to the automation materialized from its draft)
 * - ``automationeditid`` → the saved automation this setup page is editing
 */
export const RESERVED_CONVERSATION_TAG_KEYS: ReadonlySet<string> = new Set([
  ACP_SERVER_TAG_KEY,
  CLIENT_SOURCE_TAG_KEY,
  AUTOMATION_TRIGGER_TAG_KEY,
  AUTOMATION_ID_TAG_KEY,
  AUTOMATION_NAME_TAG_KEY,
  AUTOMATION_RUN_ID_TAG_KEY,
  AUTOMATION_DRAFT_ID_TAG_KEY,
  AUTOMATION_MATERIALIZED_DRAFT_ID_TAG_KEY,
  AUTOMATION_EDIT_ID_TAG_KEY,
  "title",
  GIT_PROVIDER_TAG_KEY,
  "git_provider",
  "repo_name",
  "repo",
  "repository",
  SELECTED_BRANCH_TAG_KEY,
  "selected_branch",
  "branch",
  "archiveworkspacepath",
  "workspace",
  "working_dir",
  // `pinned` / `archived` are the sidebar's pin/archive flags (see
  // `conversation-tag-flags.ts`), surfaced by the pin icon and the archived
  // presentation rather than as generic tag chips.
  "pinned",
  "archived",
  // Older rows may contain internal launch profile metadata.
  "agentprofileid",
  "agentprofilerevision",
  // Projects board state the Agent Server owns: whether the agent ended on
  // a question (`turn`, `ask`), why it resolved a conversation, and the pull
  // requests a member opened (`prs`). The board, the resolved banner and the
  // Project tab show these; a tag PATCH cannot change them.
  "turn",
  "ask",
  "resolvenote",
  "prs",
]);

/**
 * Projects tags that keep a chip (`project` shows the project's name,
 * `resolved` who resolved it) but are not editable: membership and
 * resolution change through the Projects routes, not tags.
 */
export const PROJECT_BOARD_TAG_KEYS: ReadonlySet<string> = new Set([
  "project",
  "resolved",
]);

/**
 * Every Projects tag the Agent Server owns. A tag PATCH keeps them as the
 * server has them, so clients never send them.
 */
export const SERVER_OWNED_PROJECT_TAG_KEYS: ReadonlySet<string> = new Set([
  "project",
  "turn",
  "ask",
  "resolved",
  "resolvenote",
  "prs",
]);

/** The tags a user can edit: the displayed ones minus Projects state. */
export function getEditableConversationTags(
  tags: Record<string, string> | null | undefined,
): Array<[string, string]> {
  return getDisplayConversationTags(tags).filter(
    ([key]) => !PROJECT_BOARD_TAG_KEYS.has(key.trim().toLowerCase()),
  );
}

/**
 * High-signal tag keys shown first in the chip row (before A–Z). Automation
 * setup mode should be easy to spot and filter; automations often stamp
 * ``origin``; remaining free-form tags sort alphabetically.
 */
export const PRIORITY_CONVERSATION_TAG_KEYS: readonly string[] = [
  AUTOMATION_SETUP_TAG_KEY,
  "origin",
];

/**
 * User-facing subset of a conversation's server-side tags: everything except
 * {@link RESERVED_CONVERSATION_TAG_KEYS}, as stable ``[key, value]`` entries.
 * Priority keys come first (in {@link PRIORITY_CONVERSATION_TAG_KEYS} order);
 * the rest sort A–Z so chip order doesn't shuffle between refetches.
 */
export function getDisplayConversationTags(
  tags: Record<string, string> | null | undefined,
): Array<[string, string]> {
  if (!tags) {
    return [];
  }
  // Both the reserved-key check and the priority lookup must see the same
  // normalized key: a cloud backend can stamp ``Origin`` / `` origin``, and
  // ranking those off the raw key would silently drop them out of first place.
  const priorityRank = (key: string): number => {
    const index = PRIORITY_CONVERSATION_TAG_KEYS.indexOf(
      key.trim().toLowerCase(),
    );
    return index === -1 ? Number.POSITIVE_INFINITY : index;
  };

  return Object.entries(tags)
    .filter(
      ([key, value]) =>
        !RESERVED_CONVERSATION_TAG_KEYS.has(key.trim().toLowerCase()) &&
        typeof value === "string" &&
        // Bare tags (empty value) are displayable — chips/tooltips render
        // the key. Whitespace-only values stay dropped (raw-write junk).
        (value === "" || value.trim().length > 0),
    )
    .sort(([a], [b]) => {
      const aRank = priorityRank(a);
      const bRank = priorityRank(b);
      if (aRank !== bRank) {
        return aRank - bRank;
      }
      return a.localeCompare(b);
    });
}

export function emptyHooksResponse(): GetHooksResponse {
  return { hooks: [] };
}

/** The hooks dialog's events: a workspace's configured events in SDK order. */
export function toHooksResponse(
  hookConfig: HookConfig | null,
): GetHooksResponse {
  if (!hookConfig) return emptyHooksResponse();
  return {
    hooks: [...HOOK_EVENT_FIELDS]
      .filter((eventType) => hookConfig[eventType]?.length)
      .map((eventType) => ({
        event_type: eventType,
        matchers: hookConfig[eventType].map(({ matcher, hooks }) => ({
          // The SDK's own defaults for fields a hooks.json may omit.
          matcher: matcher ?? "*",
          hooks: hooks.map((hook) => {
            // `prompt` and `system_prompt` reach Canvas over the wire but lag in
            // the client's HookDefinition; the server sends them as null when absent.
            const wireHook = hook as typeof hook & {
              prompt?: string | null;
              system_prompt?: string | null;
            };
            return {
              type: hook.type ?? HookType.COMMAND,
              command: hook.command,
              prompt: wireHook.prompt ?? undefined,
              system_prompt: wireHook.system_prompt ?? undefined,
              timeout: hook.timeout,
              async: hook.async,
            };
          }),
        })),
      })),
  };
}
