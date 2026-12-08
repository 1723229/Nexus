import {
  ArrowLeft,
  ArrowRight,
  Search,
  ShieldCheck,
  UserRoundPlus,
  UsersRound,
} from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";
import { useTranslation } from "react-i18next";
import type {
  ProjectCandidate,
  ProjectInfo,
  ProjectMember,
} from "#/api/project-registry/project-registry.api";
import { BrandButton } from "#/components/features/settings/brand-button";
import { ModalBackdrop } from "#/components/shared/modals/modal-backdrop";
import { ModalBody } from "#/components/shared/modals/modal-body";
import { ModalCloseButton } from "#/components/shared/modals/modal-close-button";
import { QueryFeedback } from "#/components/shared/query-feedback";
import {
  useProjectCandidates,
  useProjectMembers,
  useProjectMutations,
} from "#/hooks/query/use-project-registry";
import { I18nKey } from "#/i18n/declaration";
import { apiErrorCode } from "#/utils/api-error-code";
import { getApiErrorBody, getApiErrorMessage } from "#/utils/api-error-message";
import { ROLE_TEXT } from "./role-text";
import styles from "./project-members.module.css";

function displayName(account: ProjectCandidate) {
  return account.name || account.username || String(account.user_id);
}

function matches(account: ProjectCandidate, search: string) {
  const term = search.trim().toLocaleLowerCase();
  return (
    !term ||
    [account.name, account.username].some((value) =>
      value?.toLocaleLowerCase().includes(term),
    )
  );
}

function AccountLabel({ account }: { account: ProjectCandidate }) {
  const name = displayName(account);
  return (
    <>
      <span className={styles.avatar} aria-hidden>
        {Array.from(name)[0]?.toLocaleUpperCase()}
      </span>
      <span className={styles.identity}>
        <span className={styles.name} title={name}>
          {name}
        </span>
        {account.username && account.username !== name && (
          <span className={styles.username}>@{account.username}</span>
        )}
      </span>
    </>
  );
}

function Pane({
  side,
  title,
  count,
  searchLabel,
  search,
  onSearch,
  disabled,
  action,
  children,
}: {
  side: "candidate" | "member";
  title: string;
  count?: number;
  searchLabel: string;
  search: string;
  onSearch: (value: string) => void;
  disabled: boolean;
  action: ReactNode;
  children: ReactNode;
}) {
  return (
    <section aria-label={title} className={styles.pane}>
      <div className={styles.paneHead}>
        <h3>{title}</h3>
        {count !== undefined && (
          <span className={styles.count} aria-hidden>
            {count}
          </span>
        )}
      </div>
      <label className={styles.search}>
        <Search size={15} aria-hidden />
        <input
          data-testid={`project-${side}-search`}
          aria-label={searchLabel}
          placeholder={searchLabel}
          type="search"
          maxLength={100}
          value={search}
          disabled={disabled}
          onChange={(event) => onSearch(event.currentTarget.value)}
        />
      </label>
      <div className={styles.list}>{children}</div>
      <div className={styles.paneFoot}>{action}</div>
    </section>
  );
}

function mark(ids: Set<number>, id: number, checked: boolean) {
  const next = new Set(ids);
  if (checked) next.add(id);
  else next.delete(id);
  return next;
}

function MemberEditor({
  project,
  members,
  onClose,
  reload,
}: {
  project: ProjectInfo;
  members: ProjectMember[];
  onClose: () => void;
  reload: () => Promise<boolean>;
}) {
  const { t } = useTranslation("nexus");
  const [original] = useState(
    () => new Map(members.map((member) => [member.user_id, member])),
  );
  const [selected, setSelected] = useState<Map<number, ProjectCandidate>>(
    () => new Map(original),
  );
  const [candidateSearch, setCandidateSearch] = useState("");
  const [directorySearch, setDirectorySearch] = useState("");
  const [memberSearch, setMemberSearch] = useState("");
  const [toAdd, setToAdd] = useState(new Map<number, ProjectCandidate>());
  const [toRemove, setToRemove] = useState(new Set<number>());
  const [reloading, setReloading] = useState(false);
  const candidates = useProjectCandidates(project.id, directorySearch);
  const { replaceMembers } = useProjectMutations();
  const busy = replaceMembers.isPending || reloading;
  const conflict =
    apiErrorCode(getApiErrorBody(replaceMembers.error)) ===
    "project_members_changed";
  const changed =
    selected.size !== original.size ||
    [...selected.keys()].some((id) => !original.has(id));

  useEffect(() => {
    const timer = setTimeout(
      () => setDirectorySearch(candidateSearch.trim()),
      180,
    );
    return () => clearTimeout(timer);
  }, [candidateSearch]);

  const available = new Map<number, ProjectCandidate>();
  for (const account of candidates.data?.pages.flatMap(
    (page) => page.data ?? [],
  ) ?? []) {
    if (!selected.has(account.user_id) && matches(account, candidateSearch))
      available.set(account.user_id, account);
  }
  // A staged removal can be undone even if that account is on a later page.
  for (const account of original.values()) {
    if (!selected.has(account.user_id) && matches(account, candidateSearch))
      available.set(account.user_id, account);
  }
  const visibleMembers = [...selected.values()].filter((member) =>
    matches(member, memberSearch),
  );
  const title = t(I18nKey.PROJ$MANAGE_MEMBERS);

  const add = () => {
    setSelected((current) => new Map([...current, ...toAdd]));
    setToAdd(new Map());
  };
  const remove = () => {
    setSelected(
      (current) => new Map([...current].filter(([id]) => !toRemove.has(id))),
    );
    setToRemove(new Set());
  };
  const close = () => {
    if (!busy) onClose();
  };

  return (
    <ModalBackdrop
      aria-label={title}
      onClose={close}
      closeOnBackdropClick={!changed}
    >
      <ModalBody
        testID="project-members-editor"
        width="xl"
        className={styles.dialog}
      >
        <ModalCloseButton
          onClose={close}
          testId="project-member-close"
          disabled={busy}
        />
        <header className={styles.dialogHead}>
          <span className={styles.dialogIcon}>
            <UsersRound size={18} aria-hidden />
          </span>
          <div>
            <h2>{title}</h2>
            <p>{t(I18nKey.PROJ$MEMBERS_HINT)}</p>
          </div>
        </header>
        <div className={styles.panes}>
          <Pane
            side="candidate"
            title={t(I18nKey.PROJ$AVAILABLE_USERS)}
            count={candidates.hasNextPage ? undefined : available.size}
            searchLabel={t(I18nKey.PROJ$SEARCH_USERS)}
            search={candidateSearch}
            onSearch={setCandidateSearch}
            disabled={busy}
            action={
              <BrandButton
                type="button"
                variant="secondary"
                className={styles.action}
                testId="project-member-add-selected"
                isDisabled={busy || !toAdd.size}
                onClick={add}
              >
                {t(I18nKey.PROJ$ADD_SELECTED)}
                <ArrowRight size={14} aria-hidden />
                {toAdd.size > 0 && (
                  <span className={styles.count}>{toAdd.size}</span>
                )}
              </BrandButton>
            }
          >
            {[...available.values()].map((user) => (
              <label key={user.user_id} className={styles.selectRow}>
                <AccountLabel account={user} />
                <input
                  type="checkbox"
                  data-testid={`project-candidate-${user.user_id}`}
                  checked={toAdd.has(user.user_id)}
                  disabled={busy}
                  onChange={(event) => {
                    const next = new Map(toAdd);
                    if (event.currentTarget.checked)
                      next.set(user.user_id, user);
                    else next.delete(user.user_id);
                    setToAdd(next);
                  }}
                />
              </label>
            ))}
            {(candidates.isPending || candidates.isError) && (
              <QueryFeedback
                onRetry={
                  candidates.isError
                    ? () => void candidates.refetch()
                    : undefined
                }
              />
            )}
            {candidates.hasNextPage && (
              <button
                className={styles.more}
                type="button"
                data-testid="project-candidates-more"
                disabled={busy || candidates.isFetchingNextPage}
                onClick={() => void candidates.fetchNextPage()}
              >
                {t(
                  candidates.isFetchingNextPage
                    ? I18nKey.HOME$LOADING
                    : I18nKey.COMMON$VIEW_MORE,
                )}
              </button>
            )}
            {!available.size &&
              !candidates.hasNextPage &&
              !candidates.isPending &&
              !candidates.isError && (
                <p className={styles.empty}>
                  {t(I18nKey.PROJ$NO_MATCHING_USERS)}
                </p>
              )}
          </Pane>
          <Pane
            side="member"
            title={t(I18nKey.PROJ$SELECTED_MEMBERS)}
            count={selected.size}
            searchLabel={t(I18nKey.PROJ$SEARCH_MEMBERS)}
            search={memberSearch}
            onSearch={setMemberSearch}
            disabled={busy}
            action={
              <BrandButton
                type="button"
                variant="secondary"
                className={styles.action}
                testId="project-member-remove-selected"
                isDisabled={busy || !toRemove.size}
                onClick={remove}
              >
                <ArrowLeft size={14} aria-hidden />
                {t(I18nKey.PROJ$REMOVE_SELECTED)}
                {toRemove.size > 0 && (
                  <span className={styles.count}>{toRemove.size}</span>
                )}
              </BrandButton>
            }
          >
            {visibleMembers.map((member) => {
              if (member.user_id === project.created_by)
                return (
                  <div
                    key={member.user_id}
                    data-testid={`project-selected-${member.user_id}`}
                    className={styles.selectRow}
                  >
                    <AccountLabel account={member} />
                    <span className={styles.owner}>
                      <ShieldCheck size={13} aria-hidden />
                      {t(I18nKey.PROJ$OWNER)}
                    </span>
                  </div>
                );
              return (
                <label
                  key={member.user_id}
                  data-testid={`project-selected-${member.user_id}`}
                  className={styles.selectRow}
                >
                  <AccountLabel account={member} />
                  <input
                    type="checkbox"
                    data-testid={`project-selected-check-${member.user_id}`}
                    checked={toRemove.has(member.user_id)}
                    disabled={busy}
                    onChange={(event) =>
                      setToRemove(
                        mark(
                          toRemove,
                          member.user_id,
                          event.currentTarget.checked,
                        ),
                      )
                    }
                  />
                </label>
              );
            })}
            {!visibleMembers.length && (
              <p className={styles.empty}>
                {t(I18nKey.PROJ$NO_MATCHING_USERS)}
              </p>
            )}
          </Pane>
        </div>
        {replaceMembers.isError && (
          <div className={styles.error} role="alert">
            <span>
              {conflict
                ? t(I18nKey.PROJ$MEMBERS_CHANGED)
                : getApiErrorMessage(
                    replaceMembers.error,
                    t(I18nKey.PROJ$SAVE_FAILED),
                  )}
            </span>
            {conflict && (
              <BrandButton
                type="button"
                variant="secondary"
                testId="project-member-reload"
                isDisabled={busy}
                onClick={async () => {
                  setReloading(true);
                  try {
                    if (await reload()) onClose();
                  } finally {
                    setReloading(false);
                  }
                }}
              >
                {t(I18nKey.LAUNCH$TRY_AGAIN)}
              </BrandButton>
            )}
          </div>
        )}
        <footer className={styles.footer}>
          <BrandButton
            type="button"
            variant="secondary"
            testId="project-member-cancel"
            isDisabled={busy}
            onClick={close}
          >
            {t(I18nKey.BUTTON$CANCEL)}
          </BrandButton>
          <BrandButton
            type="button"
            variant="primary"
            testId="project-member-save"
            isDisabled={busy || !changed || conflict}
            aria-busy={busy}
            onClick={() =>
              replaceMembers.mutate(
                {
                  id: project.id,
                  userIds: [...selected.keys()],
                  expectedUserIds: [...original.keys()],
                },
                { onSuccess: onClose },
              )
            }
          >
            {t(I18nKey.PROJ$SAVE)}
          </BrandButton>
        </footer>
      </ModalBody>
    </ModalBackdrop>
  );
}

export function ProjectMembers({
  project,
  canManage,
}: {
  project: ProjectInfo;
  canManage: boolean;
}) {
  const { t } = useTranslation("nexus");
  const members = useProjectMembers(project.id, true);
  const [editing, setEditing] = useState(false);
  return (
    <section className={styles.section} data-testid="members-section">
      <header className={styles.sectionHead}>
        <h2>
          {t(I18nKey.PROJ$SECTION_MEMBERS)}{" "}
          {members.data && (
            <span className={styles.count}>{members.data.length}</span>
          )}
        </h2>
        {canManage && (
          <BrandButton
            type="button"
            variant="secondary"
            testId="project-manage-members"
            startContent={<UserRoundPlus size={15} aria-hidden />}
            isDisabled={!members.data}
            onClick={() => setEditing(true)}
          >
            {t(I18nKey.PROJ$MANAGE_MEMBERS)}
          </BrandButton>
        )}
      </header>
      {!members.data && (
        <QueryFeedback
          onRetry={members.isError ? () => void members.refetch() : undefined}
        />
      )}
      {members.data && (
        <ul className={styles.roster}>
          {members.data.map((member) => {
            const owner = member.user_id === project.created_by;
            return (
              <li
                key={member.user_id}
                className={styles.rosterRow}
                data-testid={`member-${member.user_id}`}
              >
                <AccountLabel account={member} />
                <span
                  className={owner ? styles.owner : styles.role}
                  data-testid={`member-role-text-${member.user_id}`}
                >
                  {owner && <ShieldCheck size={13} aria-hidden />}
                  {t(owner ? I18nKey.PROJ$OWNER : ROLE_TEXT[member.role])}
                </span>
              </li>
            );
          })}
        </ul>
      )}
      {canManage && editing && members.data && (
        <MemberEditor
          project={project}
          members={members.data}
          onClose={() => setEditing(false)}
          reload={async () => (await members.refetch()).isSuccess}
        />
      )}
    </section>
  );
}
