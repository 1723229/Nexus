import React from "react";
import { HttpError } from "@nexus/client";
import { useTranslation } from "react-i18next";
import { Link, useNavigate, useParams } from "react-router";
import { I18nKey } from "#/i18n/declaration";
import { BrandButton } from "#/components/features/settings/brand-button";
import { QueryFeedback } from "#/components/shared/query-feedback";
import { NewConversationLauncher } from "#/components/features/conversation-panel/new-conversation-launcher";
import { SettingsInput } from "#/components/features/settings/settings-input";
import { ConfirmationModal } from "#/components/shared/modals/confirmation-modal";
import { ProjectFormModal } from "#/components/features/project-registry/project-form-modal";
import {
  ROLES,
  ROLE_TEXT,
} from "#/components/features/project-registry/role-text";
import {
  useProjectMemory,
  useProjectMemoryFile,
  useProjectMembers,
  useProjectMutations,
  useProjectRequests,
  useRegistryProject,
} from "#/hooks/query/use-project-registry";
import type {
  ProjectMember,
  ProjectRole,
} from "#/api/project-registry/project-registry.api";
import { displayErrorToast } from "#/utils/custom-toast-handlers";
import { settingsLikeMainScrollClassName } from "#/utils/settings-like-page-layout-classes";
import { cn } from "#/utils/utils";

const DECISIONS = ["approved", "rejected"] as const;

const messageOf = (error: unknown, fallback: string) =>
  (error instanceof HttpError ? error.detail : undefined) ?? fallback;

function MembersSection({
  projectId,
  canChange,
  me,
}: {
  projectId: number;
  canChange: boolean;
  me: number | undefined;
}) {
  const { t } = useTranslation("nexus");
  const {
    data: members,
    isError,
    refetch,
  } = useProjectMembers(projectId, true);
  const { addMember, setRole, removeMember } = useProjectMutations();
  const [username, setUsername] = React.useState("");
  const [role, setNewRole] = React.useState<ProjectRole>("member");
  const [removing, setRemoving] = React.useState<ProjectMember | null>(null);

  const fail = (error: unknown) =>
    displayErrorToast(messageOf(error, t(I18nKey.PROJ$SAVE_FAILED)));

  const add = (event: React.FormEvent) => {
    event.preventDefault();
    if (!username.trim()) return;
    addMember.mutate(
      { id: projectId, username: username.trim(), role },
      { onSuccess: () => setUsername(""), onError: fail },
    );
  };

  return (
    <section data-testid="members-section" className="flex flex-col gap-3">
      <h2 className="text-base font-semibold">
        {t(I18nKey.PROJ$SECTION_MEMBERS)}
      </h2>
      {!members ? (
        <QueryFeedback onRetry={isError ? () => void refetch() : undefined} />
      ) : null}
      <ul className="flex flex-col gap-2">
        {(members ?? []).map((member) => (
          <li
            key={member.user_id}
            data-testid={`member-${member.user_id}`}
            className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-border px-3 py-2 text-sm"
          >
            <span className="min-w-0 wrap-anywhere">
              {member.name || member.username || member.user_id}
              {member.username && member.name ? (
                <span className="ml-2 text-xs text-tertiary-alt">
                  {member.username}
                </span>
              ) : null}
            </span>
            {canChange ? (
              <span className="flex items-center gap-2">
                <select
                  data-testid={`member-role-${member.user_id}`}
                  aria-label={t(I18nKey.PROJ$MEMBER_ROLE)}
                  value={member.role}
                  onChange={(event) =>
                    setRole.mutate(
                      {
                        id: projectId,
                        userId: member.user_id,
                        role: event.target.value as ProjectRole,
                      },
                      { onError: fail },
                    )
                  }
                  className="rounded-lg border border-control bg-base-secondary px-2 py-1 text-sm"
                >
                  {ROLES.map((item) => (
                    <option key={item} value={item}>
                      {t(ROLE_TEXT[item])}
                    </option>
                  ))}
                </select>
                <button
                  type="button"
                  data-testid={`member-remove-${member.user_id}`}
                  className="text-xs underline"
                  onClick={() => setRemoving(member)}
                >
                  {t(I18nKey.PROJ$MEMBER_REMOVE)}
                </button>
              </span>
            ) : (
              <span
                data-testid={`member-role-text-${member.user_id}`}
                className="text-xs text-tertiary-alt"
              >
                {t(ROLE_TEXT[member.role])}
                {member.user_id === me ? " ·" : ""}
              </span>
            )}
          </li>
        ))}
      </ul>
      {canChange ? (
        <form onSubmit={add} className="flex flex-wrap items-end gap-3">
          <SettingsInput
            testId="member-username"
            label={t(I18nKey.PROJ$MEMBER_USERNAME)}
            type="text"
            className="min-w-48 flex-1"
            value={username}
            onChange={setUsername}
          />
          <select
            data-testid="member-new-role"
            aria-label={t(I18nKey.PROJ$MEMBER_ROLE)}
            value={role}
            onChange={(event) => setNewRole(event.target.value as ProjectRole)}
            className="h-9 rounded-lg border border-control bg-base-secondary px-2 text-sm"
          >
            {ROLES.map((item) => (
              <option key={item} value={item}>
                {t(ROLE_TEXT[item])}
              </option>
            ))}
          </select>
          <BrandButton
            type="submit"
            variant="primary"
            testId="member-add"
            isDisabled={addMember.isPending || !username.trim()}
          >
            {t(I18nKey.PROJ$MEMBER_ADD_BUTTON)}
          </BrandButton>
        </form>
      ) : null}
      {removing ? (
        <ConfirmationModal
          text={t(I18nKey.PROJ$CONFIRM_REMOVE_MEMBER)}
          isConfirming={removeMember.isPending}
          onCancel={() => setRemoving(null)}
          onConfirm={() =>
            removeMember.mutate(
              { id: projectId, userId: removing.user_id },
              {
                onSuccess: () => setRemoving(null),
                onError: (error) => {
                  fail(error);
                  setRemoving(null);
                },
              },
            )
          }
        />
      ) : null}
    </section>
  );
}

function RequestsSection({ projectId }: { projectId: number }) {
  const { t } = useTranslation("nexus");
  const {
    data: requests,
    isError,
    refetch,
  } = useProjectRequests(projectId, true);
  const { decide } = useProjectMutations();

  return (
    <section data-testid="requests-section" className="flex flex-col gap-3">
      <h2 className="text-base font-semibold">
        {t(I18nKey.PROJ$SECTION_REQUESTS)}
      </h2>
      {!requests ? (
        <QueryFeedback onRetry={isError ? () => void refetch() : undefined} />
      ) : null}
      {requests?.length === 0 ? (
        <p className="text-sm text-tertiary-light">
          {t(I18nKey.PROJ$REQUESTS_EMPTY)}
        </p>
      ) : null}
      <ul className="flex flex-col gap-2">
        {(requests ?? []).map((request) => (
          <li
            key={request.id}
            data-testid={`request-${request.id}`}
            className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-border px-3 py-2 text-sm"
          >
            <span className="min-w-0 wrap-anywhere">
              {request.name || request.username || request.user_id}
              {request.message ? (
                <span className="block text-xs text-tertiary-alt">
                  {request.message}
                </span>
              ) : null}
            </span>
            <span className="flex flex-wrap gap-2">
              {DECISIONS.map((status) => (
                <BrandButton
                  key={status}
                  type="button"
                  variant={status === "approved" ? "primary" : "secondary"}
                  testId={`request-${status}-${request.id}`}
                  isDisabled={decide.isPending}
                  onClick={() =>
                    decide.mutate(
                      { id: projectId, requestId: request.id, status },
                      {
                        onError: (error) =>
                          displayErrorToast(
                            messageOf(error, t(I18nKey.PROJ$SAVE_FAILED)),
                          ),
                      },
                    )
                  }
                >
                  {status === "approved"
                    ? t(I18nKey.PROJ$REQUEST_APPROVE)
                    : t(I18nKey.PROJ$REQUEST_REJECT)}
                </BrandButton>
              ))}
            </span>
          </li>
        ))}
      </ul>
    </section>
  );
}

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

/** /projects/:projectId: who is in the project, who asked to join, its memory, and its settings. */
export default function ProjectPage() {
  const { t } = useTranslation("nexus");
  const navigate = useNavigate();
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
      <main
        data-testid="project-missing"
        className={cn(settingsLikeMainScrollClassName, "lg:pl-10")}
      >
        <Link to="/projects" className="text-sm underline">
          {t(I18nKey.PROJ$BACK)}
        </Link>
        <p className="mt-4 text-sm text-feedback-error">
          {t(I18nKey.ERROR$GENERIC)}
        </p>
      </main>
    );
  }

  const member = project.my_role !== null;
  const maintainer = project.my_role === "maintainer";

  return (
    <main
      data-testid="project-page"
      className={cn(settingsLikeMainScrollClassName, "lg:pl-10")}
    >
      <div className="mx-auto flex w-full min-w-0 max-w-200 flex-col gap-8">
        <div className="flex flex-col gap-2">
          <Link to="/projects" className="text-sm underline">
            {t(I18nKey.PROJ$BACK)}
          </Link>
          <div className="flex flex-wrap items-start justify-between gap-4">
            <div className="min-w-0 flex-1 basis-64 space-y-1">
              <h1
                data-testid="project-title"
                className="text-xl font-medium leading-6 text-foreground wrap-anywhere"
              >
                {project.name}
              </h1>
              {project.description ? (
                <p className="max-w-2xl text-sm text-tertiary-light wrap-anywhere">
                  {project.description}
                </p>
              ) : null}
              <p className="text-xs text-tertiary-alt">
                {project.visibility === "listed"
                  ? t(I18nKey.PROJ$BADGE_LISTED)
                  : t(I18nKey.PROJ$BADGE_PRIVATE)}
                {" · "}
                <span data-testid="project-my-role">
                  {project.my_role
                    ? t(ROLE_TEXT[project.my_role])
                    : t(I18nKey.PROJ$NOT_A_MEMBER)}
                </span>
              </p>
            </div>
            {(maintainer || project.my_role === "member") && (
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
            )}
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
          {member && !maintainer ? (
            <p
              data-testid="project-readonly-hint"
              className="text-xs text-tertiary-light"
            >
              {t(I18nKey.PROJ$READONLY)}
            </p>
          ) : null}
        </div>

        {member ? (
          <>
            <MembersSection
              projectId={project.id}
              canChange={maintainer}
              me={undefined}
            />
            {maintainer ? <RequestsSection projectId={project.id} /> : null}
            <MemorySection projectId={project.id} />
          </>
        ) : null}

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
