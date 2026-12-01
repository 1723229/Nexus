import { PermissionTypes, Permissions } from 'librechat-data-provider';
import useHasAccess from './Roles/useHasAccess';
import { useGetStartupConfig } from '~/data-provider';
import { isInterfaceFeatureEnabled } from '~/utils/featureFlags';

export default function usePersonalizationAccess() {
  const { data: startupConfig } = useGetStartupConfig();
  const hasMemoryOptOut = useHasAccess({
    permissionType: PermissionTypes.MEMORIES,
    permission: Permissions.OPT_OUT,
  });

  const memoryEnabled =
    startupConfig != null && isInterfaceFeatureEnabled(startupConfig.interface, 'memories');
  const hasAnyPersonalizationFeature = memoryEnabled && hasMemoryOptOut;

  return {
    hasMemoryOptOut: memoryEnabled && hasMemoryOptOut,
    hasAnyPersonalizationFeature,
  };
}
