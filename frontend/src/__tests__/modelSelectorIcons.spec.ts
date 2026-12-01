import { shouldRenderModelSelectorIcon } from '~/components/Chat/Menus/Endpoints/ModelSelector';

describe('model selector icon visibility', () => {
  it('hides the selected endpoint icon when conversation icons are disabled', () => {
    expect(shouldRenderModelSelectorIcon({ conversationIcons: false })).toBe(false);
  });
});
