/**
 * Answering a permission request: the decision the approval UI makes, as the option of the agent that carries it out.
 *
 * The UI knows approve, reject, edit and respond; an ACP agent offers a list of options, each of a kind (allow_once,
 * allow_always, reject_once, reject_always). Approve is the agent's allow option, the one for the rest of the conversation
 * when the person asked for that and the agent offers it; reject is its reject option. Edit and respond have nothing to
 * map to, and a decision that cannot be carried out is refused, not turned into a different one.
 */
import type { Agents } from 'librechat-data-provider';
import type { ResumeSubmitTransport } from '@librechat/chat/components';
import type { Approval, ApprovalOption, TurnView } from './adapter';
import type { AckFrame, SessionCommand } from './frames';

export class UnsupportedDecisionError extends Error {}

const first = (options: ApprovalOption[], ...kinds: string[]): string | null => {
  for (const kind of kinds) {
    const found = options.find((option) => option.kind === kind);
    if (found) {
      return found.optionId;
    }
  }
  return null;
};

/** The option of the agent that carries out the decision, or null when it offers none for it. */
export function optionFor(options: ApprovalOption[], resolution: Agents.ToolApprovalResolution): string | null {
  if (resolution.decision === 'approve') {
    return resolution.scope === 'session'
      ? first(options, 'allow_always', 'allow_once')
      : first(options, 'allow_once', 'allow_always');
  }
  if (resolution.decision === 'reject') {
    return first(options, 'reject_once', 'reject_always');
  }
  return null;
}

/** The approval a request id names, from the newest turn that has it. */
export function findApproval(turns: TurnView[], actionId: string): Approval | undefined {
  for (let at = turns.length - 1; at >= 0; at -= 1) {
    const found = Object.values(turns[at].approvals).find((approval) => approval.actionId === actionId);
    if (found) {
      return found;
    }
  }
  return undefined;
}

export interface PermissionTransportDeps {
  getTurns: () => TurnView[];
  request: (command: SessionCommand) => Promise<AckFrame>;
  newRequestId: () => string;
}

/** The approval UI's transport: a decision becomes permission_response over the session socket. */
export function createPermissionTransport({
  getTurns,
  request,
  newRequestId,
}: PermissionTransportDeps): ResumeSubmitTransport {
  return {
    submitToolApproval: async (actionId, decisions) => {
      const approval = findApproval(getTurns(), actionId);
      if (!approval) {
        throw new Error('This permission request is no longer waiting for an answer');
      }
      // The agent asks about one tool call at a time, so there is one decision to carry out.
      const [decision] = decisions;
      const optionId = decision ? optionFor(approval.options, decision) : null;
      if (!decision || optionId === null) {
        throw new UnsupportedDecisionError(`The agent offers no way to ${decision?.decision ?? 'answer'} this request`);
      }
      await request({
        type: 'permission_response',
        request_id: actionId,
        option_id: optionId,
        client_request_id: newRequestId(),
      });
    },
    submitAskAnswer: async () => {
      throw new UnsupportedDecisionError('Questions from the agent are not answered here');
    },
  };
}
