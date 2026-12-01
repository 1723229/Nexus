import { getConfigDefaults } from 'librechat-data-provider';
import { isInterfaceFeatureEnabled } from '../featureFlags';

describe('isInterfaceFeatureEnabled', () => {
  it('treats explicit backend disables as disabled', () => {
    expect(isInterfaceFeatureEnabled({ bookmarks: false }, 'bookmarks')).toBe(false);
    expect(isInterfaceFeatureEnabled({ memories: false }, 'memories')).toBe(false);
    expect(isInterfaceFeatureEnabled({ prompts: { use: false } }, 'prompts')).toBe(false);
  });

  it('keeps enabled features available, including the prompt object form', () => {
    expect(isInterfaceFeatureEnabled({ bookmarks: true }, 'bookmarks')).toBe(true);
    expect(isInterfaceFeatureEnabled({ memories: true }, 'memories')).toBe(true);
    expect(isInterfaceFeatureEnabled({ prompts: { use: true } }, 'prompts')).toBe(true);
  });

  it('matches the existing interface defaults for backward-compatible callers', () => {
    const defaults = getConfigDefaults().interface;
    expect(isInterfaceFeatureEnabled(defaults, 'bookmarks')).toBe(true);
    expect(isInterfaceFeatureEnabled(defaults, 'memories')).toBe(true);
    expect(isInterfaceFeatureEnabled(defaults, 'prompts')).toBe(true);
  });
});
