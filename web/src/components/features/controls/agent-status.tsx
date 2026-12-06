import { useChatProgress } from "#/context/chat-progress-context";
import { useTranslation } from "react-i18next";
import { useEffect, useState } from "react";
import { CircleCheck } from "lucide-react";
import { getStatusCode } from "#/utils/status";
import { ChatStopButton } from "../chat/chat-stop-button";
import { AgentState } from "#/types/agent-state";
import ClockIcon from "#/icons/u-clock-three.svg?react";
import { ChatResumeAgentButton } from "../chat/chat-play-button";
import { cn } from "#/utils/utils";
import { AgentLoading } from "./agent-loading";
import { useConversationStore } from "#/stores/conversation-store";
import CircleErrorIcon from "#/icons/circle-error.svg?react";
import { useAgentState } from "#/hooks/use-agent-state";
import {
  useHasConnectedOnceWebSocket,
  useUnifiedWebSocketStatus,
} from "#/hooks/use-unified-websocket-status";
import { useAgentNotification } from "#/hooks/use-agent-notification";
import { I18nKey } from "#/i18n/declaration";

export interface AgentStatusProps {
  className?: string;
  handleStop: () => void;
  handleResumeAgent: () => void;
  disabled?: boolean;
  isPausing?: boolean;
  /** Keep only the status control; the label stays for screen readers. */
  compact?: boolean;
  /** The running control is already available as the composer's primary button. */
  stopInComposer?: boolean;
  /** Confirmation status and actions are displayed in the reply. */
  confirmationInChat?: boolean;
}

export function AgentStatus({
  className = "",
  handleStop,
  handleResumeAgent,
  disabled = false,
  isPausing = false,
  compact = false,
  stopInComposer = false,
  confirmationInChat = false,
}: AgentStatusProps) {
  const { t } = useTranslation("nexus");
  const progressInChat = useChatProgress();
  const { setShouldShownAgentLoading } = useConversationStore();
  const { curAgentState, executionStatus } = useAgentState();

  // Trigger browser tab flash and notification sound on state changes
  useAgentNotification(curAgentState);
  const webSocketStatus = useUnifiedWebSocketStatus();
  const hasConnectedOnce = useHasConnectedOnceWebSocket();

  const statusCode = getStatusCode(
    webSocketStatus,
    executionStatus ?? null,
    hasConnectedOnce,
  );

  const shouldShownAgentLoading =
    curAgentState === AgentState.INIT ||
    curAgentState === AgentState.LOADING ||
    webSocketStatus === "CONNECTING";

  // For UI rendering - includes pause state
  const isLoading = shouldShownAgentLoading || isPausing;

  const shouldShownAgentError =
    curAgentState === AgentState.ERROR ||
    curAgentState === AgentState.RATE_LIMITED ||
    webSocketStatus === "CLOSED";

  const shouldShownAgentStop =
    !stopInComposer &&
    !shouldShownAgentError &&
    curAgentState === AgentState.RUNNING;

  const shouldShownAgentResume =
    !shouldShownAgentError &&
    (curAgentState === AgentState.STOPPED ||
      curAgentState === AgentState.PAUSED);
  const isInteractive =
    !isLoading && (shouldShownAgentStop || shouldShownAgentResume);
  const compactStatus =
    compact || (progressInChat && (isLoading || shouldShownAgentStop));
  const isDoneStatus =
    statusCode === I18nKey.CHAT_INTERFACE$AGENT_FINISHED_MESSAGE;
  const isReadyStatus = statusCode === I18nKey.AGENT_STATUS$WAITING_FOR_TASK;
  const isTransientCheckStatus = isDoneStatus || isReadyStatus;
  const [shouldRenderDoneStatus, setShouldRenderDoneStatus] = useState(true);
  const [shouldFadeDoneStatus, setShouldFadeDoneStatus] = useState(false);

  // Update global state when agent loading condition changes
  useEffect(() => {
    setShouldShownAgentLoading(!!shouldShownAgentLoading);
  }, [shouldShownAgentLoading, setShouldShownAgentLoading]);

  // This status is the flag's only writer, and the phone panel page renders
  // the drawer without it. Clear the flag on unmount so a value captured while
  // the chat was still connecting cannot cover the panel's tab content.
  useEffect(
    () => () => setShouldShownAgentLoading(false),
    [setShouldShownAgentLoading],
  );

  useEffect(() => {
    if (!isTransientCheckStatus) {
      setShouldRenderDoneStatus(true);
      setShouldFadeDoneStatus(false);
      return;
    }

    setShouldRenderDoneStatus(true);
    setShouldFadeDoneStatus(false);

    const fadeTimer = window.setTimeout(() => {
      setShouldFadeDoneStatus(true);
    }, 1000);

    const hideTimer = window.setTimeout(() => {
      setShouldRenderDoneStatus(false);
    }, 1500);

    return () => {
      window.clearTimeout(fadeTimer);
      window.clearTimeout(hideTimer);
    };
  }, [isTransientCheckStatus]);

  if (
    ((stopInComposer ||
      (confirmationInChat &&
        curAgentState === AgentState.AWAITING_USER_CONFIRMATION)) &&
      webSocketStatus === "OPEN" &&
      !isLoading) ||
    (isTransientCheckStatus && !shouldRenderDoneStatus)
  ) {
    return null;
  }

  return (
    <div
      className={cn(
        "flex items-center gap-1 min-w-0",
        isTransientCheckStatus && "transition-opacity duration-500",
        shouldFadeDoneStatus && "opacity-0",
        className,
      )}
    >
      <span
        className={cn(
          "text-2xs text-muted font-normal leading-5 min-w-0 max-w-full truncate",
          isTransientCheckStatus && "@max-[360px]:sr-only",
          compactStatus && "sr-only",
        )}
        title={t(statusCode)}
      >
        {t(statusCode)}
      </span>
      <div
        title={compactStatus ? t(statusCode) : undefined}
        className={cn(
          "box-border content-stretch flex flex-row gap-0.75 items-center justify-center overflow-clip px-0.5 py-1 relative rounded-pill shrink-0 size-6 transition-all duration-200 active:scale-95 bg-transparent text-muted hover:bg-contrast/10 hover:text-contrast",
          isInteractive ? "cursor-pointer" : "cursor-default",
          isInteractive && "[@media(pointer:coarse)]:size-11",
          isLoading && "text-warning",
          !isLoading && shouldShownAgentError && "text-status-error",
          !isLoading && isTransientCheckStatus && "text-status-success",
        )}
      >
        {isLoading && <AgentLoading />}
        {!isLoading && shouldShownAgentStop && (
          <ChatStopButton handleStop={handleStop} />
        )}
        {!isLoading && shouldShownAgentResume && (
          <ChatResumeAgentButton
            onAgentResumed={handleResumeAgent}
            disabled={disabled}
          />
        )}
        {!isLoading && shouldShownAgentError && (
          <CircleErrorIcon
            className="w-4 h-4 text-current"
            data-testid="circle-error-icon"
          />
        )}
        {!isLoading &&
          !shouldShownAgentStop &&
          !shouldShownAgentResume &&
          !shouldShownAgentError &&
          (isTransientCheckStatus ? (
            <CircleCheck className="w-4 h-4 text-current" />
          ) : (
            <ClockIcon className="w-4 h-4 text-current" />
          ))}
      </div>
    </div>
  );
}

export default AgentStatus;
