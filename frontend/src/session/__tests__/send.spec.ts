import { failureText, isSendable, startsConversation, turnBody, turnsUrl } from '../send';
import type { TSubmission } from 'librechat-data-provider';

const submission = (conversationId: string | null, extra: Record<string, unknown> = {}): TSubmission =>
  ({
    userMessage: {
      messageId: 'a1b2c3d4-0000-4000-8000-000000000001',
      parentMessageId: '00000000-0000-0000-0000-000000000000',
      conversationId,
      text: 'hello',
      sender: 'User',
      isCreatedByUser: true,
    },
    messages: [],
    isTemporary: false,
    conversation: { conversationId, endpoint: 'dsh', ...extra },
    endpointOption: { endpoint: 'dsh', model: 'm1' },
    clientRequestId: 'req-1',
  }) as unknown as TSubmission;

describe('isSendable', () => {
  it('accepts the submission the composer builds', () => {
    expect(isSendable(submission('12'))).toBe(true);
  });

  it('refuses null, and the empty object useNewConvo writes to reset a pane', () => {
    expect(isSendable(null)).toBe(false);
    expect(isSendable(undefined)).toBe(false);
    expect(isSendable({} as TSubmission)).toBe(false);
  });

  it('refuses a submission that lacks what the payload is built from', () => {
    const { userMessage: _u, ...withoutMessage } = submission('12');
    expect(isSendable(withoutMessage as unknown as TSubmission)).toBe(false);
    expect(isSendable({ ...submission('12'), conversation: undefined } as unknown as TSubmission)).toBe(false);
    expect(isSendable({ ...submission('12'), endpointOption: undefined } as unknown as TSubmission)).toBe(false);
  });
});

describe('turnsUrl', () => {
  it('addresses the turns route of the api', () => {
    expect(turnsUrl()).toMatch(/\/api\/turns$/);
  });
});

describe('startsConversation', () => {
  it.each([null, '', 'new'])('is true when the conversation id is %p', (id) => {
    expect(startsConversation(submission(id))).toBe(true);
  });

  it('is false for a conversation that exists', () => {
    expect(startsConversation(submission('12'))).toBe(false);
  });
});

describe('turnBody', () => {
  it('carries what the server reads: the text, the ids the message is shown under, the endpoint, the model and the request id', () => {
    const body = turnBody(submission('12'));
    expect(body).toMatchObject({
      text: 'hello',
      messageId: 'a1b2c3d4-0000-4000-8000-000000000001',
      parentMessageId: '00000000-0000-0000-0000-000000000000',
      conversationId: '12',
      endpoint: 'dsh',
      model: 'm1',
      clientRequestId: 'req-1',
    });
  });

  it('names no conversation for a new one, and the project it belongs to', () => {
    const body = turnBody(submission('new', { chatProjectId: '7' }));
    expect(body.conversationId).toBeNull();
    expect(body.projectId).toBe('7');
  });

  it('leaves the project out when a conversation that exists is written to', () => {
    expect(turnBody(submission('12', { chatProjectId: '7' }))).not.toHaveProperty('projectId');
  });

  it('keeps a regeneration marked, so the server answers the message again', () => {
    expect(turnBody({ ...submission('12'), isRegenerate: true } as TSubmission)).toMatchObject({ isRegenerate: true });
  });
});

describe('failureText', () => {
  it('prefers the reason the server gave', () => {
    expect(failureText({ response: { data: { detail: 'This conversation already has a turn in progress' } } })).toBe(
      'This conversation already has a turn in progress',
    );
  });

  it('falls back to the message of the error, and then to a plain sentence', () => {
    expect(failureText(new Error('Network Error'))).toBe('Network Error');
    expect(failureText({})).toBe('The message could not be sent');
  });
});
