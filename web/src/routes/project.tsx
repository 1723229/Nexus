import React from "react";
import { HttpError } from "@nexus/client";
import { useTranslation } from "react-i18next";
import { Link, useNavigate, useParams } from "react-router";
import { I18nKey } from "#/i18n/declaration";
import { BrandButton } from "#/components/features/settings/brand-button";
import { QueryFeedback } from "#/components/shared/query-feedback";
import { NewConversationLauncher } from "#/components/features/conversation-panel/new-conversation-launcher";
import { ConfirmationModal } from "#/components/shared/modals/confirmation-modal";
import { ProjectFormModal } from "#/components/features/project-registry/project-form-modal";
import { ROLE_TEXT } from "#/components/features/project-registry/role-text";
import { ProjectMembers } from "#/components/features/project-registry/project-members";
import { useCurrentUser } from "#/hooks/query/use-current-user";
import {
  useProjectMemory,
  useProjectMemoryFile,
  useProjectMutations,
  useRegistryProject,
} from "#/hooks/query/use-project-registry";
import { displayErrorToast } from "#/utils/custom-toast-handlers";
import {
  workspacePageClassName,
  workspacePageTitleClassName,
} from "#/utils/settings-like-page-layout-classes";
import { cn } from "#/utils/utils";

const messageOf = (error: unknown, fallback: string) =>
  (error instanceof HttpError ? error.detail : undefined) ?? fallback;

function MemorySection({ projectId }: { projectId: number }) {
  const { t } = useTranslation("nexus");
  const { data: files, isError, refetch } = useProjectMemory(projectId, true);
  const [open, setOpen] = React.useState<string | null>(null);
  const shown = useProjectMemoryFile(projectId, open);

  return (
    <section data-testid="memory-section" className="flex flex-col gap-3">
      <h2 className="text-base font-semibold">
        {t(I18nKey.PROJ$SECTION_MEMORY)}
      </h2>
      <p className="text-xs text-tertiary-light">
        {t(I18nKey.PROJ$MEMORY_HINT)}
      </p>
      {!files ? (
        <QueryFeedback onRetry={isError ? () => void refetch() : undefined} />
      ) : null}
      {files?.length === 0 ? (
        <p className="text-sm text-tertiary-light">
          {t(I18nKey.PROJ$MEMORY_EMPTY)}
        </p>
      ) : null}
      <ul className="flex flex-col gap-2">
        {(files ?? []).map((file) => (
          <li key={file.name}>
            <button
              type="button"
              data-testid={`memory-file-${file.name}`}
              className="max-w-full text-left text-sm underline wrap-anywhere"
              onClick={() => setOpen(file.name)}
            >
              {file.name}
            </button>
          </li>
        ))}
      </ul>
      {open && !shown.data ? (
        <QueryFeedback
          onRetry={shown.isError ? () => void shown.refetch() : undefined}
        />
      ) : null}
      {shown.data ? (
        <pre
          data-testid="memory-content"
          className="max-h-80 overflow-auto whitespace-pre-wrap rounded-lg border border-border p-3 text-xs wrap-anywhere"
        >
          {shown.data.content}
        </pre>
      ) : null}
    </section>
  );
}

/** /projects/:projectId: members, memory, and settings. */
export default function ProjectPage() {
  const { t } = useTranslation("nexus");
  const navigate = useNavigate();
  const { data: user } = useCurrentUser();
  const { projectId: raw } = useParams();
  const id = raw && /^\d+$/.test(raw) ? Number(raw) : null;
  const { data: project, isLoading, isError } = useRegistryProject(id);
  const { remove } = useProjectMutations();
  const [editing, setEditing] = React.useState(false);
  const [confirmDelete, setConfirmDelete] = React.useState(false);

  if (isLoading) {
    return (
      <div className="flex h-full items-center justify-center">
        <QueryFeedback />
      </div>
    );
  }
  if (isError || !project || id === null) {
    return (
      <main data-testid="project-missing" className={workspacePageClassName}>
        <Link to="/projects" className="text-sm underline">
          {t(I18nKey.PROJ$BACK)}
        </Link>
        <p className="mt-4 text-sm text-feedback-error">
          {t(I18nKey.ERROR$GENERIC)}
        </p>
      </main>
    );
  }

  const isOwner = user?.id === project.created_by;
  const maintainer = project.my_role === "maintainer";

  return (
    <main data-testid="project-page" className={workspacePageClassName}>
      <div className="flex min-w-0 flex-col gap-8">
        <div className="flex flex-col gap-2">
          <Link to="/projects" className="text-sm underline">
            {t(I18nKey.PROJ$BACK)}
          </Link>
          <div className="flex flex-wrap items-start justify-between gap-4">
            <div className="min-w-0 flex-1 basis-64 space-y-1">
              <h1
                data-testid="project-title"
                className={cn(workspacePageTitleClassName, "wrap-anywhere")}
              >
                {project.name}
              </h1>
              {project.description ? (
                <p className="max-w-2xl text-sm text-tertiary-light wrap-anywhere">
                  {project.description}
                </p>
              ) : null}
              <p className="text-xs text-tertiary-alt">
                <span data-testid="project-my-role">
                  {t(isOwner ? I18nKey.PROJ$OWNER : ROLE_TEXT[project.my_role])}
                </span>
              </p>
            </div>
            <NewConversationLauncher
              projectId={project.id}
              trigger={({ onClick, disabled }) => (
                <BrandButton
                  type="button"
                  testId="project-new-chat"
                  variant="primary"
                  onClick={onClick}
                  isDisabled={disabled}
                >
                  {t(I18nKey.SIDEBAR$NEW_CHAT)}
                </BrandButton>
              )}
            />
            {maintainer ? (
              <BrandButton
                type="button"
                variant="secondary"
                testId="project-edit"
                onClick={() => setEditing(true)}
              >
                {t(I18nKey.PROJ$SECTION_SETTINGS)}
              </BrandButton>
            ) : null}
          </div>
          {!maintainer ? (
            <p
              data-testid="project-readonly-hint"
              className="text-xs text-tertiary-light"
            >
              {t(I18nKey.PROJ$READONLY)}
            </p>
          ) : null}
        </div>

        <ProjectMembers
          key={project.id}
          project={project}
          canManage={isOwner}
        />
        <MemorySection key={`memory-${project.id}`} projectId={project.id} />

        {maintainer ? (
          <div>
            <BrandButton
              type="button"
              variant="danger"
              testId="project-delete"
              onClick={() => setConfirmDelete(true)}
            >
              {t(I18nKey.PROJ$DELETE)}
            </BrandButton>
          </div>
        ) : null}
      </div>

      {editing ? (
        <ProjectFormModal
          project={project}
          onClose={() => setEditing(false)}
          onDone={() => setEditing(false)}
        />
      ) : null}
      {confirmDelete ? (
        <ConfirmationModal
          text={t(I18nKey.PROJ$CONFIRM_DELETE)}
          isConfirming={remove.isPending}
          onCancel={() => setConfirmDelete(false)}
          onConfirm={() =>
            remove.mutate(project.id, {
              onSuccess: () => navigate("/projects"),
              onError: (error) => {
                displayErrorToast(
                  messageOf(error, t(I18nKey.PROJ$SAVE_FAILED)),
                );
                setConfirmDelete(false);
              },
            })
          }
        />
      ) : null}
    </main>
  );
}
