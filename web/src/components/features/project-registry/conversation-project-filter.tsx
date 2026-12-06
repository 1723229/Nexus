import { useConversationProjectFilter } from "#/stores/conversation-project-filter-store";
import { useEffect } from "react";
import { useTranslation } from "react-i18next";
import { useRegistryProjects } from "#/hooks/query/use-project-registry";
import { I18nKey } from "#/i18n/declaration";

export function ConversationProjectFilter() {
  const { t } = useTranslation("nexus");
  const { data: projects } = useRegistryProjects();
  const { projectId, select } = useConversationProjectFilter();
  useEffect(() => {
    if (
      projects &&
      projectId !== null &&
      !projects.some((p) => p.id === projectId && p.my_role !== null)
    ) {
      select(null);
    }
  }, [projects, projectId, select]);
  return (
    <div className="px-1 pb-2">
      <select
        className="w-full cursor-pointer rounded-lg border border-contrast/10 bg-canvas-base px-2 py-1.5 text-xs font-medium text-muted focus-visible:outline"
        aria-label={t(I18nKey.PROJ$TITLE)}
        data-testid="conversation-project-filter"
        value={projectId ?? ""}
        onChange={(event) =>
          select(event.target.value ? Number(event.target.value) : null)
        }
      >
        <option value="">{t(I18nKey.PROJ$ALL_MY_CONVERSATIONS)}</option>
        {projects
          ?.filter((p) => p.my_role !== null)
          .map((p) => (
            <option key={p.id} value={p.id}>
              {p.name}
            </option>
          ))}
      </select>
    </div>
  );
}
