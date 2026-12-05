import { I18nKey } from "#/i18n/declaration";
import type { SandboxStatus } from "#/api/conversation-service/agent-server-conversation-service.types";
import { ExecutionStatus } from "#/types/agent-server/core/base/common";
import { WebSocketConnectionState } from "#/contexts/conversation-websocket-context";

const ACTIVE_EXECUTION_STATUSES: ReadonlySet<ExecutionStatus> = new Set([
  ExecutionStatus.IDLE,
  ExecutionStatus.RUNNING,
  ExecutionStatus.WAITING_FOR_CONFIRMATION,
  ExecutionStatus.FINISHED,
]);

export function isExecutionActive(
  status: ExecutionStatus | null | undefined,
): boolean {
  return !!status && ACTIVE_EXECUTION_STATUSES.has(status);
}

/**
 * Whether the conversation's runtime can be stopped. A cloud sandbox keeps
 * running after the agent is interrupted, so it stays stoppable while RUNNING.
 * Local conversations have no sandbox status and follow the agent's state.
 */
export function canStopRuntime(
  executionStatus: ExecutionStatus | null | undefined,
  sandboxStatus?: SandboxStatus | null,
): boolean {
  return isExecutionActive(executionStatus) || sandboxStatus === "RUNNING";
}

export function isExecutionPaused(
  status: ExecutionStatus | null | undefined,
): boolean {
  return status === ExecutionStatus.PAUSED;
}

export function isExecutionErrored(
  status: ExecutionStatus | null | undefined,
): boolean {
  return status === ExecutionStatus.ERROR || status === ExecutionStatus.STUCK;
}

export function getStatusCode(
  webSocketConnectionState: WebSocketConnectionState,
  executionStatus: ExecutionStatus | null,
  // Distinguishes a connection drop-and-recover from the very first
  // connect, so a background-tab reconnect reads "Reconnecting" instead of
  // the more alarming-sounding (and less accurate) "Connecting".
  hasConnectedOnce?: boolean,
) {
  if (executionStatus === "error") {
    return I18nKey.AGENT_STATUS$ERROR_OCCURRED;
  }

  if (executionStatus === ExecutionStatus.PAUSED) {
    return I18nKey.CHAT_INTERFACE$STOPPED;
  }

  // Websocket has disconnected...
  if (webSocketConnectionState && webSocketConnectionState !== "OPEN") {
    switch (webSocketConnectionState) {
      case "CLOSED":
      case "CLOSING":
        return hasConnectedOnce
          ? I18nKey.CHAT_INTERFACE$RECONNECTING
          : I18nKey.CHAT_INTERFACE$DISCONNECTED;
      case "CONNECTING":
        return hasConnectedOnce
          ? I18nKey.CHAT_INTERFACE$RECONNECTING
          : I18nKey.CHAT_INTERFACE$CONNECTING;
      default:
        throw new Error(
          `Unknown WebsocketConnectionState: ${webSocketConnectionState}`,
        );
    }
  }

  if (executionStatus && executionStatus !== ExecutionStatus.STUCK) {
    switch (executionStatus) {
      case ExecutionStatus.IDLE:
        return I18nKey.AGENT_STATUS$WAITING_FOR_TASK;
      case ExecutionStatus.RUNNING:
        return I18nKey.AGENT_STATUS$RUNNING_TASK;
      case ExecutionStatus.WAITING_FOR_CONFIRMATION:
        return I18nKey.AGENT_STATUS$WAITING_FOR_USER_CONFIRMATION;
      case ExecutionStatus.FINISHED:
        return I18nKey.CHAT_INTERFACE$AGENT_FINISHED_MESSAGE;
      default:
        throw new Error(`Unknown executionStatus: ${executionStatus}`);
    }
  }

  return I18nKey.CHAT_INTERFACE$AGENT_ERROR_MESSAGE;
}
