import { useTranslation } from "react-i18next";
import { formatTimeDelta } from "#/utils/format-time-delta";
import { cn } from "#/utils/utils";
import { I18nKey } from "#/i18n/declaration";
import { ExecutionStatus } from "#/types/agent-server/core/base/common";
import { isExecutionPaused } from "#/utils/status";
import { getDisplayConversationTags } from "#/api/agent-server-adapter";
import { ConversationTagChips } from "./conversation-tag-chips";
import { CONVERSATION_CARD_META_CHIP_CLASSNAME } from "./conversation-card-meta-chip";

interface ConversationCardFooterProps {
  lastUpdatedAt: string;
  createdAt?: string;
  executionStatus?: ExecutionStatus | null;
  showTimestamp?: boolean;
  llmModel?: string | null;
  showAgentChip?: boolean;
  /**
   * Server-side conversation tags (``AppConversation.tags``). Non-reserved
   * entries render as value-only chips so API-/automation-born
   * conversations can surface attribution (e.g. ``origin: slack`` → ``slack``).
   */
  tags?: Record<string, string> | null;
  /**
   * Whether to render the tag-chip row. Wired to the conversation panel's
   * "Tags" toggle.
   */
  showTags?: boolean;
  /**
   * Marks the conversation as archived. Archived rows are hidden from the list
   * unless the panel's "Show archived" toggle is on, so the chip is what tells
   * the user why an otherwise ordinary row is visible.
   */
  isArchived?: boolean;
}

export function ConversationCardFooter({
  lastUpdatedAt,
  createdAt,
  executionStatus,
  showTimestamp = true,
  llmModel,
  showAgentChip = false,
  tags = null,
  showTags = false,
  isArchived = false,
}: ConversationCardFooterProps) {
  const { t } = useTranslation("nexus");

  const isPaused = isExecutionPaused(executionStatus);

  // Match title text start: 18px status column + gap-2 (8px).
  const metadataIndentClass =
    executionStatus !== undefined ? "pl-6.5" : undefined;

  const displayTags: Array<[string, string]> = showTags
    ? getDisplayConversationTags(tags)
    : [];

  return (
    <div
      className={cn(
        "flex flex-col gap-0.5 mt-0.5 w-full min-w-0",
        isPaused && "opacity-60",
      )}
    >
      <div
        className={cn(
          "flex flex-row items-center gap-2 w-full min-w-0",
          metadataIndentClass,
        )}
      >
        <div className="flex items-center gap-2 shrink-0 ml-auto">
          {showTimestamp && (createdAt ?? lastUpdatedAt) && (
            <p className="text-xs text-muted text-right">
              <time>
                {`${formatTimeDelta(lastUpdatedAt ?? createdAt)} ${t(I18nKey.CONVERSATION$AGO)}`}
              </time>
            </p>
          )}
        </div>
      </div>
      {showAgentChip && llmModel ? (
        <div className={metadataIndentClass}>
          <span
            data-testid="conversation-card-agent-chip"
            className={CONVERSATION_CARD_META_CHIP_CLASSNAME}
            title={llmModel}
          >
            <span className="truncate leading-4">{llmModel}</span>
          </span>
        </div>
      ) : null}
      {isArchived ? (
        <div className={metadataIndentClass}>
          <span
            data-testid="conversation-card-archived-chip"
            className={CONVERSATION_CARD_META_CHIP_CLASSNAME}
          >
            {t(I18nKey.COMMON$ARCHIVED)}
          </span>
        </div>
      ) : null}
      {displayTags.length > 0 ? (
        <div className={metadataIndentClass}>
          <ConversationTagChips tags={displayTags} />
        </div>
      ) : null}
    </div>
  );
}
