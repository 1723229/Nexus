import { useParams, Navigate } from 'react-router-dom';
import { PermissionTypes, Permissions } from 'librechat-data-provider';
import PromptForm from '../forms/PromptForm';
import { useHasAccess } from '~/hooks';
import { useGetStartupConfig } from '~/data-provider';
import { isInterfaceFeatureEnabled } from '~/utils/featureFlags';

export default function InlinePromptsView() {
  const { promptId } = useParams();

  const hasAccess = useHasAccess({
    permissionType: PermissionTypes.PROMPTS,
    permission: Permissions.USE,
  });
  const { data: startupConfig } = useGetStartupConfig();

  if (
    !hasAccess ||
    startupConfig == null ||
    !isInterfaceFeatureEnabled(startupConfig.interface, 'prompts')
  ) {
    return <Navigate to="/c/new" replace />;
  }

  return (
    <div className="bg-surface-primary-alt flex h-full w-full flex-col overflow-y-auto">
      <PromptForm promptId={promptId} />
    </div>
  );
}
