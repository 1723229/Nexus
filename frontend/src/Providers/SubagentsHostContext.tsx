import { useMemo, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { CSSTransition } from 'react-transition-group';
import { ScrollToBottom } from '@librechat/chat/components';
import { dataService } from 'librechat-data-provider';
import { setDefaultSubagentsHost } from '@librechat/chat/react';
import type {
  SubagentsHost,
  MessagePartsHost,
  TaskContentScope,
  SubagentTaskContent,
  SubagentNavigation,
  SubagentThreadRead,
  SubagentToolCallPart,
  SubagentJumpToLatestProps,
  SubagentThreadReadOptions,
} from '@librechat/chat/react';
import type { ToolCallPartParams } from 'librechat-data-provider';
import { useToolCallPartQuery, useSubagentThreadQuery } from '~/data-provider';
import {
  useSubagentTaskContentQuery,
  useSubagentToolContentQuery,
} from '~/data-provider/Subagents/content';
import ApprovalProvider from '~/components/Chat/Messages/Content/ApprovalContext';
import { useParentSubagentIndex } from '~/data-provider/Subagents/parents';
import useNavigateToConvo from '~/hooks/Conversations/useNavigateToConvo';
import { ARTIFACTS_SHEET_MAX_WIDTH } from '~/utils/breakpoints';
import useScaledMaxWidth from '~/hooks/useScaledMaxWidth';
import { useAgentsMapContext } from './AgentsMapContext';

/** A task's recovered content, read only while `enabled`. */
function useTaskContent(
  scope: TaskContentScope,
  { enabled }: { enabled: boolean },
): SubagentTaskContent {
  const query = useSubagentTaskContentQuery(scope, { enabled });
  return {
    data: query.data,
    isError: query.isError,
    isUnavailable: query.isUnavailable,
    refetch: () => void query.refetch(),
  };
}

function useThread(
  parentConversationId: string,
  threadId: string,
  taskId: string,
  { keepPreviousData, refetchInterval }: SubagentThreadReadOptions,
): SubagentThreadRead {
  const config =
    keepPreviousData == null && refetchInterval == null
      ? undefined
      : {
          ...(keepPreviousData == null ? {} : { keepPreviousData }),
          ...(refetchInterval == null ? {} : { refetchInterval }),
        };
  /** The panel's plain reads pass no options, so the query keeps its own schedule. */
  const args: Parameters<typeof useSubagentThreadQuery> =
    config == null
      ? [parentConversationId, threadId, taskId]
      : [parentConversationId, threadId, taskId, config];
  const query = useSubagentThreadQuery(...args);
  return {
    data: query.data,
    isLoading: query.isLoading,
    isError: query.isError,
    isPreviousData: query.isPreviousData,
    isReadinessPending: query.isReadinessPending,
    refetch: query.refetch,
  };
}

function useToolCallPart(
  params: ToolCallPartParams,
  options: { enabled: boolean },
  revision?: string,
): SubagentToolCallPart {
  const query = useToolCallPartQuery(params, options, revision);
  return {
    data: query.data,
    isError: query.isError,
    refetch: query.refetch,
  };
}

function useNavigation(): SubagentNavigation {
  const { navigateToConvo } = useNavigateToConvo();
  const navigate = useNavigate();
  return {
    openConversation: (conversation) => navigateToConvo(conversation),
    openConversationId: (conversationId) => navigate(`/c/${encodeURIComponent(conversationId)}`),
  };
}

const ignoreMessage: ReturnType<MessagePartsHost['useMessagesAsk']> = () => undefined;
const useNoMessagesAsk: MessagePartsHost['useMessagesAsk'] = () => ignoreMessage;

/** A child conversation's parts host: an ask inside it never reaches the parent's messages view. */
function useChildPartsHost(host: MessagePartsHost): MessagePartsHost {
  return useMemo(() => ({ ...host, useMessagesAsk: useNoMessagesAsk }), [host]);
}

/** The transcript's jump-to-latest control with the app's fade: the button takes pointers and
 *  focus only once the enter transition has settled. */
function JumpToLatest({ visible, onClick, maximizeChatSpace }: SubagentJumpToLatestProps) {
  const ref = useRef<HTMLDivElement>(null);
  const [isSettled, setIsSettled] = useState(false);
  return (
    <CSSTransition
      in={visible}
      timeout={{ enter: 300, exit: 180 }}
      classNames="scroll-animation"
      unmountOnExit={true}
      appear={true}
      nodeRef={ref}
      onEntered={() => setIsSettled(true)}
      onExit={() => setIsSettled(false)}
    >
      <ScrollToBottom
        ref={ref}
        scrollHandler={onClick}
        maximizeChatSpace={maximizeChatSpace}
        interactive={isSettled}
      />
    </CSSTransition>
  );
}

/** What subagent transcripts read from the app: the jump-to-latest fade that still lives here,
 *  the task-scoped reads, the parent's subagent index and the agents map. Registered as the
 *  default when this module loads. */
export const appSubagentsHost: SubagentsHost = {
  renderJumpToLatest: (props) => <JumpToLatest {...props} />,
  useTaskContent,
  useToolContent: useSubagentToolContentQuery,
  useAgentsMap: useAgentsMapContext,
  useChildPartsHost,
  useThread,
  loadThread: (...args) => dataService.getSubagentThread(...args),
  useToolCallPart,
  useNavigation,
  useSheetLayout: () => useScaledMaxWidth(ARTIFACTS_SHEET_MAX_WIDTH),
  useParentSubagentIndex,
  renderApprovalScope: ({ scopeKey, children }) => (
    <ApprovalProvider key={scopeKey}>{children}</ApprovalProvider>
  ),
};

setDefaultSubagentsHost(appSubagentsHost);
