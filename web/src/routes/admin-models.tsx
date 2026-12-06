import { ModelRouting } from "#/components/features/settings/model-routing";
import { useCurrentUser } from "#/hooks/query/use-current-user";
import { ModelManagementNavigation } from "#/components/features/settings/model-management-navigation";
export default function SharedModels() {
  const { data: user } = useCurrentUser();
  return user?.is_superuser ? (
    <>
      <ModelManagementNavigation />
      <ModelRouting scope="global" />
    </>
  ) : null;
}
