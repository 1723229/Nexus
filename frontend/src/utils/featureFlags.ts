import type { TInterfaceConfig } from 'librechat-data-provider';

export type InterfaceFeature = 'bookmarks' | 'memories' | 'prompts';

/** Returns the backend-advertised availability of a feature in the interface config. */
export function isInterfaceFeatureEnabled(
  interfaceConfig: Partial<TInterfaceConfig> | null | undefined,
  feature: InterfaceFeature,
): boolean {
  const value = interfaceConfig?.[feature];
  if (feature === 'prompts' && typeof value === 'object' && value !== null) {
    return value.use !== false;
  }
  return value !== false;
}
