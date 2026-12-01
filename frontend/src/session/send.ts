/**
 * Sending a prompt: the submission the composer built is posted to POST /api/turns, in the body the old send path already made
 * (createPayload), so the server reads one shape. The answer says the turn was queued and under which conversation; the answer
 * itself arrives over the session socket.
 *
 * A prompt goes over HTTP and not over the socket: HTTP says for sure whether it was taken, the access token is refreshed by
 * the request layer, and a first message of a new conversation has no socket to travel on yet. The socket carries the same
 * prompt as a command for clients that have one open, and the server treats both alike: the same client request id never
 * stores or runs anything twice.
 */
import { Constants, apiBaseUrl, createPayload, request } from 'librechat-data-provider';
import type { TSubmission } from 'librechat-data-provider';

export interface SentTurn {
  message: { messageId?: string; conversationId?: string };
  turn: { id: number; conversationId: string; status: string; attempt: number };
}

export const turnsUrl = (): string => `${apiBaseUrl()}/api/turns`;

/**
 * Whether a value of the submission atom is a prompt to send. The atom also holds `{}`, which useNewConvo writes to reset a pane
 * while keeping it non-null, and null; neither is a turn, and sending either would build a payload from nothing.
 */
export function isSendable(value: TSubmission | null | undefined): value is TSubmission {
  return value != null && value.userMessage != null && value.conversation != null && value.endpointOption != null;
}

/** Whether the submission starts a conversation: it has none yet, or the placeholder id of the landing page. */
export function startsConversation(submission: Pick<TSubmission, 'conversation'>): boolean {
  const id = submission.conversation?.conversationId;
  return !id || id === Constants.NEW_CONVO;
}

/** The request body of a submission; a new conversation also names the project it belongs to. */
export function turnBody(submission: TSubmission): Record<string, unknown> {
  const { payload } = createPayload(submission);
  const body: Record<string, unknown> = { ...payload };
  if (startsConversation(submission)) {
    body.conversationId = null;
    const projectId = submission.conversation?.chatProjectId;
    if (projectId != null && body.projectId == null) {
      body.projectId = projectId;
    }
  }
  return body;
}

export function sendTurn(submission: TSubmission): Promise<SentTurn> {
  return request.post(turnsUrl(), turnBody(submission));
}

/** The reason a failed send gives, as far as the response carries one. */
export function failureText(error: unknown): string {
  const response = (error as { response?: { data?: { detail?: unknown; message?: unknown } } })?.response?.data;
  const detail = response?.detail ?? response?.message;
  if (typeof detail === 'string' && detail) {
    return detail;
  }
  return error instanceof Error && error.message ? error.message : 'The message could not be sent';
}
