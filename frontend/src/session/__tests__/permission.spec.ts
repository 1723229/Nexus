import type { Agents } from 'librechat-data-provider';
import { createPermissionTransport, findApproval, optionFor, UnsupportedDecisionError } from '../permission';
import type { Approval, ApprovalOption, TurnView } from '../adapter';
import type { AckFrame, SessionCommand } from '../frames';

const OPTIONS: ApprovalOption[] = [
  { optionId: 'allow-once', name: 'Allow once', kind: 'allow_once' },
  { optionId: 'allow-always', name: 'Always', kind: 'allow_always' },
  { optionId: 'reject-once', name: 'Reject', kind: 'reject_once' },
];

const decision = (patch: Partial<Agents.ToolApprovalResolution>): Agents.ToolApprovalResolution => ({
  tool_call_id: 't1',
  decision: 'approve',
  ...patch,
});

const turn = (approvals: Record<string, Approval>): TurnView => ({
  turnId: 1,
  replyId: 'u1_',
  inputMessageId: 'u1',
  finished: false,
  finishedAt: null,
  status: null,
  errorMessage: null,
  parts: [],
  approvals,
});

describe('optionFor', () => {
  it('approves with the allow-once option, and for the conversation only when asked and offered', () => {
    expect(optionFor(OPTIONS, decision({}))).toBe('allow-once');
    expect(optionFor(OPTIONS, decision({ scope: 'once' }))).toBe('allow-once');
    expect(optionFor(OPTIONS, decision({ scope: 'session' }))).toBe('allow-always');
  });

  it('falls back to the other allow option when the one asked for is not offered', () => {
    expect(optionFor(OPTIONS.filter((o) => o.kind !== 'allow_always'), decision({ scope: 'session' }))).toBe('allow-once');
    expect(optionFor(OPTIONS.filter((o) => o.kind !== 'allow_once'), decision({}))).toBe('allow-always');
  });

  it('rejects with the reject option', () => {
    expect(optionFor(OPTIONS, decision({ decision: 'reject' }))).toBe('reject-once');
  });

  it('has nothing for a decision the agent cannot take, or an option it does not offer', () => {
    expect(optionFor(OPTIONS, decision({ decision: 'edit' }))).toBeNull();
    expect(optionFor(OPTIONS, decision({ decision: 'respond' }))).toBeNull();
    expect(optionFor(OPTIONS.filter((o) => o.kind.startsWith('allow')), decision({ decision: 'reject' }))).toBeNull();
    expect(optionFor([], decision({}))).toBeNull();
  });
});

describe('findApproval', () => {
  it('finds a request by its id, in the newest turn that has it', () => {
    const old: Approval = { actionId: 'a:1', options: [] };
    const fresh: Approval = { actionId: 'a:1', options: OPTIONS };
    expect(findApproval([turn({ a: old }), turn({ a: fresh })], 'a:1')).toBe(fresh);
    expect(findApproval([turn({ a: old })], 'nope')).toBeUndefined();
  });
});

describe('createPermissionTransport', () => {
  const setup = (approvals: Record<string, Approval>, answer: () => Promise<AckFrame> = async () => ({ type: 'ack', client_request_id: 'r1' })) => {
    const sent: SessionCommand[] = [];
    const transport = createPermissionTransport({
      getTurns: () => [turn(approvals)],
      request: (command) => {
        sent.push(command);
        return answer();
      },
      newRequestId: () => 'r1',
    });
    return { sent, transport };
  };

  it('sends the option the decision maps to, naming the request it answers', async () => {
    const { sent, transport } = setup({ t1: { actionId: 't1:1', options: OPTIONS } });
    await transport.submitToolApproval('t1:1', [decision({ scope: 'session' })]);
    expect(sent).toEqual([
      { type: 'permission_response', request_id: 't1:1', option_id: 'allow-always', client_request_id: 'r1' },
    ]);
  });

  it('refuses a request that is not waiting any more, and sends nothing', async () => {
    const { sent, transport } = setup({});
    await expect(transport.submitToolApproval('gone', [decision({})])).rejects.toThrow(/no longer waiting/);
    expect(sent).toEqual([]);
  });

  it('refuses a decision the agent cannot take, and sends nothing', async () => {
    const { sent, transport } = setup({ t1: { actionId: 't1:1', options: OPTIONS } });
    await expect(transport.submitToolApproval('t1:1', [decision({ decision: 'edit' })])).rejects.toBeInstanceOf(
      UnsupportedDecisionError,
    );
    await expect(transport.submitToolApproval('t1:1', [])).rejects.toBeInstanceOf(UnsupportedDecisionError);
    expect(sent).toEqual([]);
  });

  it('passes on the failure of the server', async () => {
    const { transport } = setup({ t1: { actionId: 't1:1', options: OPTIONS } }, () => Promise.reject(new Error('refused')));
    await expect(transport.submitToolApproval('t1:1', [decision({})])).rejects.toThrow('refused');
  });

  it('does not answer questions from the agent', async () => {
    const { transport } = setup({});
    await expect(transport.submitAskAnswer('q', 'yes')).rejects.toBeInstanceOf(UnsupportedDecisionError);
  });
});
