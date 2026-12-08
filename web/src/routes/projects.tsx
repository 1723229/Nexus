import React from "react";
import { Folder, Plus } from "lucide-react";
import { useTranslation } from "react-i18next";
import { Link, useNavigate, useSearchParams } from "react-router";
import { I18nKey } from "#/i18n/declaration";
import { BrandButton } from "#/components/features/settings/brand-button";
import { ProjectFormModal } from "#/components/features/project-registry/project-form-modal";
import { useRegistryProjects } from "#/hooks/query/use-project-registry";
import { ROLE_TEXT } from "#/components/features/project-registry/role-text";
import { useCurrentUser } from "#/hooks/query/use-current-user";
import {
  extensionModuleCardGridClassName,
  extensionModuleCardInteractiveClassName,
  extensionModuleCardSurfaceClassName,
  extensionModuleEmptyStateClassName,
} from "#/utils/extension-module-card-classes";
import {
  workspacePageClassName,
  workspacePageTitleClassName,
} from "#/utils/settings-like-page-layout-classes";
import { cn } from "#/utils/utils";

export default function ProjectsPage() {
  const { t } = useTranslation("nexus");
  const navigate = useNavigate();
  const { data: user } = useCurrentUser();
  const { data: projects, isLoading, isError } = useRegistryProjects();
  const [creating, setCreating] = React.useState(false);
  const [searchParams, setSearchParams] = useSearchParams();

  // The sidebar's New project button links to /projects?new=1.
  React.useEffect(() => {
    if (searchParams.get("new") === "1") {
      setCreating(true);
      setSearchParams({}, { replace: true });
    }
  }, [searchParams, setSearchParams]);

  return (
    <main data-testid="projects-page" className={workspacePageClassName}>
      <div className="@container flex min-w-0 flex-col gap-7">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div className="min-w-0 flex-1 basis-64 space-y-2">
            <h1 className={workspacePageTitleClassName}>
              {t(I18nKey.PROJ$MANAGEMENT)}
            </h1>
            <p className="max-w-2xl text-sm text-tertiary-light">
              {t(I18nKey.PROJ$DESCRIPTION)}
            </p>
          </div>
          <BrandButton
            type="button"
            variant="primary"
            testId="project-new"
            startContent={<Plus size={16} aria-hidden />}
            className="flex-shrink-0 whitespace-nowrap"
            onClick={() => setCreating(true)}
          >
            {t(I18nKey.PROJ$NEW)}
          </BrandButton>
        </div>

        {isLoading ? (
          <div className="h-8 w-8 animate-spin rounded-full border-2 border-transparent border-t-contrast" />
        ) : null}
        {isError ? (
          <p className="text-sm text-feedback-error">
            {t(I18nKey.ERROR$GENERIC)}
          </p>
        ) : null}
        {projects?.length === 0 ? (
          <div
            data-testid="projects-empty"
            className={extensionModuleEmptyStateClassName}
          >
            <p className="text-sm text-contrast">{t(I18nKey.PROJ$EMPTY)}</p>
          </div>
        ) : null}
        {projects && projects.length > 0 ? (
          <div className={extensionModuleCardGridClassName}>
            {projects.map((project) => (
              <Link
                key={project.id}
                to={`/projects/${project.id}`}
                data-testid="project-row"
                data-project-id={project.id}
                className={cn(
                  "flex min-h-33 flex-col gap-2 overflow-hidden p-4 text-start",
                  extensionModuleCardSurfaceClassName,
                  extensionModuleCardInteractiveClassName,
                )}
              >
                <Folder size={20} aria-hidden className="mb-1 text-muted" />
                <h2
                  className="truncate text-base font-semibold"
                  title={project.name}
                >
                  {project.name}
                </h2>
                <p
                  className="text-xs text-tertiary-alt"
                  data-testid={`project-role-${project.id}`}
                >
                  {t(
                    user?.id === project.created_by
                      ? I18nKey.PROJ$OWNER
                      : ROLE_TEXT[project.my_role],
                  )}
                </p>
                {project.description && (
                  <p className="line-clamp-2 text-xs text-tertiary-alt">
                    {project.description}
                  </p>
                )}
              </Link>
            ))}
          </div>
        ) : null}
      </div>

      {creating ? (
        <ProjectFormModal
          onClose={() => setCreating(false)}
          onDone={(made) => {
            setCreating(false);
            if (made) navigate(`/projects/${made.id}`);
          }}
        />
      ) : null}
    </main>
  );
}
