import { useCallback, useEffect, useId, useMemo, useRef, useState } from 'react';
import { Maximize2, Minimize2 } from 'lucide-react';
import { ContentTypes } from 'librechat-data-provider';
import { Alert, Button, cn, useLocalize } from '@librechat/client';
import type { SearchResultData, TMessageContentParts } from 'librechat-data-provider';
import type { ReactNode, UIEvent } from 'react';
import type { ChildActivity, ChildActivityItem } from '../../react/subagents/adapters';
import type { ToolContentQuery } from '../../react/parts/disclosure';
import {
  isAbnormalTerminalStatus,
  isLiveSubagentStatus,
  subagentStatusIcon,
  subagentStatusLabelKey,
} from '../../react/subagents/status';
import { ToolContentQueryContext } from '../../react/parts/disclosure';
import { useChatSurface } from '../../react/subagents/surface';
import { useSubagentsHost } from '../../react/subagents/host';
import ScrollToBottom from '../messages/ScrollToBottom';
import { useMessagePartsHost } from '../../react/host';
import EmptyText from '../EmptyText';

const AT_BOTTOM_THRESHOLD_PX = 120;
export function SubagentActivityScrollSurface({
  children,
  padded = true,
  headerInset = false,
}: {
  children: ReactNode;
  padded?: boolean;
  /** Clears the panel's overlay header, which floats above this surface so the
   *  thread scrolls under it rather than starting below a solid bar. */
  headerInset?: boolean;
}): ReactNode {
  const scrollRef = useRef<HTMLDivElement>(null);
  const contentRef = useRef<HTMLDivElement>(null);
  const [isAtBottom, setIsAtBottom] = useState(true);
  const followBottom = useRef(true);
  const { showScrollButton: scrollButtonPreference, maximizeChatSpace } = useChatSurface();
  const { renderJumpToLatest } = useSubagentsHost();

  useEffect(() => {
    const scroll = scrollRef.current;
    const content = contentRef.current;
    if (scroll == null || content == null || typeof ResizeObserver === 'undefined') return;
    const observer = new ResizeObserver(() => {
      if (followBottom.current) scroll.scrollTop = scroll.scrollHeight;
    });
    observer.observe(content);
    return () => observer.disconnect();
  }, []);

  const handleScroll = useCallback((event: UIEvent<HTMLDivElement>) => {
    const element = event.currentTarget;
    followBottom.current =
      element.scrollHeight - element.scrollTop - element.clientHeight <= AT_BOTTOM_THRESHOLD_PX;
    setIsAtBottom(followBottom.current);
  }, []);

  const scrollToBottom = useCallback(() => {
    followBottom.current = true;
    scrollRef.current?.scrollTo({
      top: scrollRef.current.scrollHeight,
      behavior: 'smooth',
    });
    setIsAtBottom(true);
  }, []);

  const jumpVisible = !isAtBottom && scrollButtonPreference;
  let jump: ReactNode = null;
  if (renderJumpToLatest != null) {
    jump = renderJumpToLatest({ visible: jumpVisible, onClick: scrollToBottom, maximizeChatSpace });
  } else if (jumpVisible) {
    jump = (
      <ScrollToBottom
        scrollHandler={scrollToBottom}
        maximizeChatSpace={maximizeChatSpace}
        interactive
      />
    );
  }

  return (
    <div className="relative flex min-h-0 flex-1 flex-col">
      <div
        ref={scrollRef}
        onScroll={handleScroll}
        className={cn('min-h-0 flex-1 overflow-y-auto', padded && 'px-4 py-4')}
        data-subagent-activity-scroll-surface
      >
        <div ref={contentRef} className={cn(headerInset && 'pt-13')}>
          {children}
        </div>
      </div>
      {jump}
    </div>
  );
}

const toContentPart = (item: Exclude<ChildActivityItem, { type: 'steer' }>): TMessageContentParts => {
  if (item.type === 'writing') {
    return {
      type: ContentTypes.TEXT,
      text: item.text,
      ...(item.phase == null ? {} : { phase: item.phase }),
    } as TMessageContentParts;
  }
  if (item.type === 'reasoning') {
    if (item.text == null || item.text === '') {
      return {
        type: ContentTypes.THINK,
        think: '',
        reasoning_unavailable: true,
        ...(item.label == null ? {} : { reasoning_label: item.label }),
      } as TMessageContentParts;
    }
    return {
      type: ContentTypes.THINK,
      think: item.text,
      ...(item.label == null ? {} : { reasoning_label: item.label }),
    } as TMessageContentParts;
  }
  if (item.type === 'activity_label') {
    return {
      type: ContentTypes.ACTIVITY_LABEL,
      [ContentTypes.ACTIVITY_LABEL]: item.label,
      ...(item.labelType == null ? {} : { activity_label_type: item.labelType }),
      ...(item.toolCallIds == null ? {} : { tool_call_ids: item.toolCallIds }),
      ...(item.activityStartIndex == null ? {} : { activity_start_index: item.activityStartIndex }),
      ...(item.activityEndIndex == null ? {} : { activity_end_index: item.activityEndIndex }),
      ...(item.activityCount == null ? {} : { activity_count: item.activityCount }),
      ...(item.agentIds == null ? {} : { agent_ids: item.agentIds }),
      ...(item.status == null ? {} : { status: item.status }),
      ...(item.pending == null ? {} : { pending: item.pending }),
    } as TMessageContentParts;
  }
  return {
    type: ContentTypes.TOOL_CALL,
    [ContentTypes.TOOL_CALL]: {
      id: item.toolCallId,
      name: item.name,
      args: item.input ?? '',
      output: item.output ?? '',
      progress: item.status === 'running' ? 0.1 : 1,
      ...(item.status === 'running' ? {} : { runStepStatus: item.status }),
      ...(item.toolPreparationStartedAt == null
        ? {}
        : { toolPreparationStartedAt: item.toolPreparationStartedAt }),
      ...(item.toolDispatchedAt == null ? {} : { toolDispatchedAt: item.toolDispatchedAt }),
      ...(item.toolPreparationDurationMs == null
        ? {}
        : { toolPreparationDurationMs: item.toolPreparationDurationMs }),
      ...(item.toolExecutionDurationMs == null
        ? {}
        : { toolExecutionDurationMs: item.toolExecutionDurationMs }),
      ...(item.inputValidationError === true ? { inputValidationError: true } : {}),
      ...(item.approval == null ? {} : { approval: item.approval }),
    },
  } as TMessageContentParts;
};

export const getActivityContent = (activity: ChildActivity): TMessageContentParts[] =>
  activity.content ??
  activity.items
    .filter((item): item is Exclude<typeof item, { type: 'steer' }> => item.type !== 'steer')
    .map(toContentPart);

function SubagentPrompt({ prompt }: { prompt: string }) {
  const localize = useLocalize();
  const { renderMarkdown } = useMessagePartsHost();
  const [expanded, setExpanded] = useState(false);
  const headingId = useId();
  const contentId = useId();
  const toggleLabel = expanded ? localize('com_ui_collapse') : localize('com_ui_expand');
  return (
    <section
      aria-labelledby={headingId}
      className="border-border-light bg-surface-secondary text-text-primary mb-3 shrink-0 overflow-hidden rounded-lg border"
    >
      <div className="border-border-inset flex min-h-[2.75rem] items-center justify-between gap-3 border-b px-3 py-2">
        <h3 id={headingId} className="text-text-primary text-sm font-medium">
          {localize('com_ui_prompt')}
        </h3>
        <Button
          variant="quiet"
          size="compact"
          onClick={() => setExpanded((value) => !value)}
          aria-controls={contentId}
          aria-expanded={expanded}
          aria-label={toggleLabel}
          title={toggleLabel}
        >
          {expanded ? <Minimize2 size={14} aria-hidden /> : <Maximize2 size={14} aria-hidden />}
          <span className="hidden sm:inline">{toggleLabel}</span>
        </Button>
      </div>
      <div
        id={contentId}
        className={cn(
          'relative min-w-0 px-4 py-3',
          expanded ? 'overflow-visible' : 'max-h-32 overflow-hidden',
        )}
      >
        <div className="markdown prose prose-sm message-content light text-text-primary w-full max-w-none break-words">
          {renderMarkdown({
            content: prompt,
            variant: 'lite',
            isLatestMessage: false,
            codeExecution: false,
          })}
        </div>
        {!expanded && (
          <div
            className="from-surface-secondary pointer-events-none absolute inset-x-0 bottom-0 h-12 bg-gradient-to-t to-transparent"
            aria-hidden
          />
        )}
      </div>
    </section>
  );
}

export function SubagentActivityContent({
  activity,
  activityId,
  state = 'ready',
  showPrompt = true,
  conversationId = null,
  underHeaderIcon = false,
  content,
  authorHeader,
  searchResults,
  toolContentQuery,
}: {
  toolContentQuery?: ToolContentQuery;
  authorHeader?: ReactNode;
  searchResults?: Record<string, SearchResultData>;
  content?: TMessageContentParts[];
  activity: ChildActivity;
  activityId?: string;
  state?: 'ready' | 'loading' | 'error';
  showPrompt?: boolean;
  conversationId?: string | null;
  /** Set when this body sits directly beneath a `MessageRow` author header, so
   *  the streaming dot centers on the header icon's axis as it does in main
   *  chat (see `EmptyTextPart`). */
  underHeaderIcon?: boolean;
}): ReactNode {
  const localize = useLocalize();
  const host = useMessagePartsHost();
  const showThinking = host.useShowThinking();
  const isSubmitting = isLiveSubagentStatus(activity.status);
  const parts = useMemo(() => content ?? getActivityContent(activity), [content, activity]);
  const errorNotice = (
    <Alert variant="error" role="alert">
      {localize('com_ui_conversation_load_error')}
    </Alert>
  );

  let body: ReactNode;
  if (state === 'loading' && parts.length === 0) {
    body = <EmptyText underHeaderIcon={underHeaderIcon} />;
  } else if (state === 'error' && parts.length === 0) {
    body = errorNotice;
  } else if (parts.length === 0) {
    body = isSubmitting ? <EmptyText underHeaderIcon={underHeaderIcon} /> : null;
  } else {
    body = (
      <ToolContentQueryContext.Provider value={toolContentQuery ?? null}>
        {host.renderContentParts({
          content: parts,
          messageId: activity.messageId ?? activityId ?? 'subagent-activity-panel',
          conversationId,
          attachments: activity.attachments,
          searchResults,
          authorHeader,
          isSubmitting,
          showThinking,
        })}
      </ToolContentQueryContext.Provider>
    );
  }

  return (
    <div className="flex max-w-full flex-col gap-0">
      {showPrompt && activity.prompt != null && <SubagentPrompt prompt={activity.prompt} />}
      {state === 'error' && parts.length > 0 && errorNotice}
      {body}
      {activity.content == null &&
        activity.activityTruncated !== true &&
        activity.items.some((item) => {
          if (item.type === 'tool')
            return item.inputTruncated === true || item.outputTruncated === true;
          if (item.type === 'activity_label') return item.labelTruncated === true;
          return item.textTruncated === true;
        }) && (
          <div role="status" className="text-text-secondary mt-2 text-xs">
            {localize('com_ui_subagent_activity_details_unavailable')}
          </div>
        )}
    </div>
  );
}

export function SubagentStatus({ activity }: { activity: ChildActivity }): ReactNode {
  const localize = useLocalize();
  const StatusIcon = subagentStatusIcon(activity.status);
  return (
    <div
      className={cn(
        'text-text-secondary flex items-center gap-1 text-xs',
        activity.status === 'failed' || activity.status === 'interrupted'
          ? 'text-status-error'
          : '',
      )}
      aria-live="polite"
    >
      <StatusIcon size={13} aria-hidden />
      <span>{localize(subagentStatusLabelKey(activity.status))}</span>
    </div>
  );
}

/** One child run's transcript: its prompt and content, scrollable or embedded. */
export function SubagentActivity({
  activity,
  activityId,
  state = 'ready',
  embedded = false,
  showPrompt = true,
  headerInset = false,
  notice,
}: {
  activity: ChildActivity;
  activityId?: string;
  state?: 'ready' | 'loading' | 'error';
  embedded?: boolean;
  showPrompt?: boolean;
  headerInset?: boolean;
  notice?: ReactNode;
}): ReactNode {
  const statusHeader = isAbnormalTerminalStatus(activity.status) ? (
    <div className="border-border-light shrink-0 border-b px-4 py-2">
      <SubagentStatus activity={activity} />
    </div>
  ) : null;
  const content = (
    <>
      {notice}
      <SubagentActivityContent
        activity={activity}
        activityId={activityId}
        state={state}
        showPrompt={showPrompt}
      />
    </>
  );

  if (embedded) {
    return (
      <section className="border-border-light border-b last:border-b-0" data-subagent-thread-turn>
        {statusHeader}
        <div className="px-4 py-4">{content}</div>
      </section>
    );
  }

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      {statusHeader}
      <SubagentActivityScrollSurface headerInset={headerInset}>
        {content}
      </SubagentActivityScrollSurface>
    </div>
  );
}
