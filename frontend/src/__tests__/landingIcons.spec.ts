import { shouldRenderLandingIcon } from '~/components/Chat/Landing';

describe('landing icon visibility', () => {
  it('hides the welcome icon when conversation icons are disabled', () => {
    expect(shouldRenderLandingIcon({ conversationIcons: false }, false, false)).toBe(false);
  });
});
