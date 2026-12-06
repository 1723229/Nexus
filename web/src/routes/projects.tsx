import React from "react";
import { Folder, Plus } from "lucide-react";
import { HttpError } from "@nexus/client";
import { useTranslation } from "react-i18next";
import { useNavigate, useSearchParams } from "react-router";
import { I18nKey } from "#/i18n/declaration";
import { BrandButton } from "#/components/features/settings/brand-button";
import { ProjectFormModal } from "#/components/features/project-registry/project-form-modal";
import { ModalBackdrop } from "#/components/shared/modals/modal-backdrop";
import {
  useProjectMutations,
  useRegistryProjects,
} from "#/hooks/query/use-project-registry";
import type { ProjectInfo } from "#/api/project-registry/project-registry.api";
import { ROLE_TEXT } from "#/components/features/project-registry/role-text";
import {
  displayErrorToast,
  displaySuccessToast,
} from "#/utils/custom-toast-handlers";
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

const ASK_CONFLICT = 409;

/** Asks to join a listed project, with an optional reason. */
function AskToJoinModal({
  project,
  onClose,
}: {
  project: ProjectInfo;
  onClose: () => void;
}) {
  const { t } = useTranslation("nexus");
  const { askToJoin } = useProjectMutations();
  const [message, setMessage] = React.useState("");

  const send = (event: React.FormEvent) => {
    event.preventDefault();
    askToJoin.mutate(
      { id: project.id, message },
      {
        onSuccess: () => {
          displaySuccessToast(t(I18nKey.PROJ$ASK_SENT));
          onClose();
        },
        onError: (error) => {
          if (error instanceof HttpError && error.status === ASK_CONFLICT) {
            displayErrorToast(t(I18nKey.PROJ$ASK_PENDING));
            onClose();
            return;
          }
          displayErrorToast(
            (error instanceof HttpError ? error.detail : undefined) ??
              t(I18nKey.PROJ$SAVE_FAILED),
          );
        },
      },
    );
  };

  return (
    <ModalBackdrop
      onClose={askToJoin.isPending ? undefined : onClose}
      aria-label={t(I18nKey.PROJ$ASK_TO_JOIN)}
    >
      <form
        data-testid="ask-to-join"
        onSubmit={send}
        className="flex w-110 max-w-[90vw] flex-col gap-4 rounded-xl border border-border bg-base-secondary p-6"
      >
        <h2 className="text-lg font-medium">{project.name}</h2>
        <label className="flex flex-col gap-2 text-sm">
          {t(I18nKey.PROJ$ASK_MESSAGE)}
          <textarea
            data-testid="ask-message"
            rows={3}
            value={message}
            onChange={(event) => setMessage(event.target.value)}
            className="rounded-lg border border-control bg-base-secondary p-2"
          />
        </label>
        <div className="flex justify-end gap-3">
          <BrandButton
            type="button"
            variant="secondary"
            testId="ask-cancel"
            onClick={onClose}
          >
            {t(I18nKey.BUTTON$CANCEL)}
          </BrandButton>
          <BrandButton
            type="submit"
            variant="primary"
            testId="ask-send"
            isDisabled={askToJoin.isPending}
          >
            {t(I18nKey.PROJ$SEND)}
          </BrandButton>
        </div>
      </form>
    </ModalBackdrop>
  );
}

/** /projects: the projects the account is in and the listed ones it could ask to join. */
export default function ProjectsPage() {
  const { t } = useTranslation("nexus");
  const navigate = useNavigate();
  const { data: projects, isLoading, isError } = useRegistryProjects();
  const [creating, setCreating] = React.useState(false);
  const [asking, setAsking] = React.useState<ProjectInfo | null>(null);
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
              {t(I18nKey.PROJ$TITLE)}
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
            {projects.map((project) => {
              const member = project.my_role !== null;
              return (
                <div
                  key={project.id}
                  data-testid="project-row"
                  data-project-id={project.id}
                  role={member ? "button" : undefined}
                  tabIndex={member ? 0 : undefined}
                  onClick={
                    member
                      ? () => navigate(`/projects/${project.id}`)
                      : undefined
                  }
                  onKeyDown={
                    member
                      ? (event) => {
                          if (event.key === "Enter" || event.key === " ") {
                            event.preventDefault();
                            navigate(`/projects/${project.id}`);
                          }
                        }
                      : undefined
                  }
                  className={cn(
                    "flex min-h-33 flex-col gap-2 overflow-hidden p-4 text-left",
                    extensionModuleCardSurfaceClassName,
                    member && extensionModuleCardInteractiveClassName,
                  )}
                >
                  <Folder size={20} aria-hidden className="mb-1 text-muted" />
                  <h2
                    className="truncate text-base font-semibold"
                    title={project.name}
                  >
                    {project.name}
                  </h2>
                  <p className="text-xs text-tertiary-alt">
                    <span data-testid={`project-visibility-${project.id}`}>
                      {project.visibility === "listed"
                        ? t(I18nKey.PROJ$BADGE_LISTED)
                        : t(I18nKey.PROJ$BADGE_PRIVATE)}
                    </span>
                    {" · "}
                    <span data-testid={`project-role-${project.id}`}>
                      {project.my_role
                        ? t(ROLE_TEXT[project.my_role])
                        : t(I18nKey.PROJ$NOT_A_MEMBER)}
                    </span>
                  </p>
                  {project.description ? (
                    <p className="line-clamp-2 text-xs text-tertiary-alt">
                      {project.description}
                    </p>
                  ) : null}
                  {member ? null : (
                    <BrandButton
                      type="button"
                      variant="secondary"
                      testId={`project-ask-${project.id}`}
                      onClick={() => setAsking(project)}
                    >
                      {t(I18nKey.PROJ$ASK_TO_JOIN)}
                    </BrandButton>
                  )}
                </div>
              );
            })}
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
      {asking ? (
        <AskToJoinModal project={asking} onClose={() => setAsking(null)} />
      ) : null}
    </main>
  );
}
