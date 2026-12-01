import { createPayload, EModelEndpoint } from 'librechat-data-provider';
import type { TSubmission } from 'librechat-data-provider';

describe('Artifact generation payload', () => {
  it('sends the web default Artifacts mode to the agents endpoint', () => {
    const submission = {
      userMessage: {
        messageId: 'user-1',
        conversationId: 'convo-1',
        parentMessageId: '00000000-0000-0000-0000-000000000000',
        isCreatedByUser: true,
        text: 'build it',
      },
      conversation: { conversationId: 'convo-1', endpoint: EModelEndpoint.agents },
      endpointOption: { endpoint: EModelEndpoint.agents, agent_id: 'agent_1' },
      ephemeralAgent: { artifacts: 'shadcnui' },
      messages: [],
    } as unknown as TSubmission;

    const { payload } = createPayload(submission);

    expect(payload.ephemeralAgent).toEqual({ artifacts: 'default' });
  });
});
