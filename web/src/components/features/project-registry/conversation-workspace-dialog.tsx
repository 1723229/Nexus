import React from "react";
import { useTranslation } from "react-i18next";
import { useRegistryProjects } from "#/hooks/query/use-project-registry";
import { I18nKey } from "#/i18n/declaration";
import { ConfirmationModal } from "#/components/shared/modals/confirmation-modal";

export function ConversationWorkspaceDialog({
  current,
  pending,
  onSelect,
  onClose,
}: {
  current: number | null;
  pending: boolean;
  onSelect: (project: number | null) => void;
  onClose: () => void;
}) {
  const { t } = useTranslation("nexus");
  const projects = useRegistryProjects();
  const [value, setValue] = React.useState<number | null>(current ?? null);
  const joined = projects.data?.filter((p) => p.my_role !== null);
  return (
    <ConfirmationModal
      text={t(I18nKey.PROJ$MOVE_CHAT)}
      isConfirming={pending}
      confirmDisabled={
        value === current || projects.isLoading || projects.isError
      }
      onConfirm={() => onSelect(value)}
      onCancel={onClose}
    >
      <select
        aria-label={t(I18nKey.PROJ$CHOOSE_WORKSPACE)}
        data-testid="conversation-workspace"
        value={value ?? ""}
        onChange={(e) =>
          setValue(e.target.value ? Number(e.target.value) : null)
        }
        className="rounded-lg border border-border bg-base-secondary p-2 text-contrast"
      >
        <option value="">{t(I18nKey.PROJ$PERSONAL_WORKSPACE)}</option>
        {current !== null && !joined?.some((p) => p.id === current) && (
          <option value={current} disabled>
            #{current}
          </option>
        )}
        {joined?.map((p) => (
          <option key={p.id} value={p.id}>
            {p.name}
          </option>
        ))}
      </select>
      {projects.isError && <p role="alert">{t(I18nKey.ERROR$GENERIC)}</p>}
    </ConfirmationModal>
  );
}
