import { I18nKey } from "#/i18n/declaration";
import i18n from "#/i18n";
import { OHEvent } from "#/stores/use-event-store";
import { ChatCompletionToolParam } from "#/types/agent-server/core";
import { isSystemPromptEvent } from "#/types/agent-server/type-guards";
import { redactCustomSecrets } from "#/utils/redact-custom-secrets";

export interface SystemMessageForModal {
  content: string;
  tools: ChatCompletionToolParam[] | Record<string, unknown>[] | null;
  nexus_version: string | null;
  agent_class: string | null;
}

export function adaptSystemMessage(
  events: OHEvent[],
): SystemMessageForModal | null {
  const systemPromptEvent = events.find(isSystemPromptEvent);

  if (!systemPromptEvent) {
    return null;
  }

  // dynamic_context is the runtime-injected tail of the same system prompt the
  // model receives, so append it to show the full message as one block.
  const prompt = systemPromptEvent.system_prompt.text;
  const legacyPlaceholder =
    "This conversation is powered by an ACP server. The system prompt and tools are managed by the ACP server and are not available for display.";
  const publicPlaceholder =
    "System instructions and tools are managed by the platform.";
  const managed = prompt === legacyPlaceholder || prompt === publicPlaceholder;
  const displayedPrompt = managed
    ? i18n.t(I18nKey.CONVERSATION$PLATFORM_MANAGED_INSTRUCTIONS, {
        ns: "nexus",
        defaultValue: publicPlaceholder,
      })
    : prompt;
  const context = systemPromptEvent.dynamic_context?.text;
  const dynamicContextText = managed
    ? context
        ?.replace(/<CUSTOM_SECRETS>[\s\S]*?(?:<\/CUSTOM_SECRETS>|$)/gi, "")
        .trim()
    : context;
  const content = dynamicContextText
    ? `${displayedPrompt.trimEnd()}\n\n${redactCustomSecrets(dynamicContextText)}`
    : displayedPrompt;

  return {
    content,
    tools: systemPromptEvent.tools ?? null,
    nexus_version: null,
    agent_class: null,
  };
}
