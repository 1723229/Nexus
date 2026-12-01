import { shouldHideSelectedAuthor } from '@librechat/chat/components/messages/ContentRow';

describe('assistant author visibility', () => {
  it('hides a regular assistant author when the selected endpoint is configured to own the header', () => {
    expect(
      shouldHideSelectedAuthor({
        hideSelectedAuthor: true,
        isCreatedByUser: false,
        agent: undefined,
        conversation: { conversationId: 'c1', endpoint: 'dsh', model: 'dsh-model' },
      }),
    ).toBe(true);
  });
});
