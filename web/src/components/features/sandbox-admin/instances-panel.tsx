import React from "react";
import { useTranslation } from "react-i18next";
import { BrandButton } from "#/components/features/settings/brand-button";
import { ConfirmationModal } from "#/components/shared/modals/confirmation-modal";
import { QueryFeedback } from "#/components/shared/query-feedback";
import { I18nKey } from "#/i18n/declaration";
import {
  useSandboxCapacity,
  useSandboxInstances,
  useStopSandbox,
} from "#/hooks/query/use-sandbox-admin";
import type { SandboxInstanceRow } from "#/api/sandbox-admin-service/sandbox-admin-service.api";
import { displayApiErrorToast } from "#/utils/custom-toast-handlers";
import { extensionModuleEmptyStateClassName } from "#/utils/extension-module-card-classes";

const when = (value: string | null) =>
  value ? new Date(value).toLocaleString() : "—";

function CapacitySummary() {
  const { t } = useTranslation("nexus");
  const { data, isError, refetch } = useSandboxCapacity();
  if (!data) {
    return (
      <QueryFeedback onRetry={isError ? () => void refetch() : undefined} />
    );
  }

  return (
    <div data-testid="sandbox-capacity" className="flex flex-col gap-1">
      <p className="text-sm font-medium tabular-nums">
        {t(I18nKey.SBOXADM$CAPACITY_USED, {
          used: data.used,
          total: data.total,
          available: data.available,
        })}
      </p>
      <p className="text-xs text-tertiary-light tabular-nums">
        {t(I18nKey.SBOXADM$CAPACITY_LIMITS, {
          memory: data.memory_slots,
          cpu: data.cpu_slots,
          platform: data.admin_limit,
        })}
      </p>
    </div>
  );
}

export function InstancesPanel() {
  return (
    <div className="flex min-w-0 flex-col gap-4">
      <CapacitySummary />
      <InstancesList />
    </div>
  );
}

function InstancesList() {
  const { t } = useTranslation("nexus");
  const { data, isError, refetch } = useSandboxInstances();
  const stop = useStopSandbox();
  const [stopping, setStopping] = React.useState<SandboxInstanceRow | null>(
    null,
  );

  if (!data) {
    return (
      <QueryFeedback onRetry={isError ? () => void refetch() : undefined} />
    );
  }
  if (data.length === 0) {
    return (
      <div
        data-testid="sandbox-instances-empty"
        className={extensionModuleEmptyStateClassName}
      >
        <p className="text-sm text-contrast">
          {t(I18nKey.SBOXADM$RUNNING_EMPTY)}
        </p>
      </div>
    );
  }

  return (
    <div data-testid="sandbox-instances" className="overflow-x-auto">
      <table className="w-full min-w-xl text-left text-xs">
        <thead className="text-tertiary-light">
          <tr>
            <th className="py-2 pr-3">{t(I18nKey.SBOXADM$COL_OWNER)}</th>
            <th className="py-2 pr-3">{t(I18nKey.SBOXADM$COL_CONVERSATION)}</th>
            <th className="py-2 pr-3">{t(I18nKey.SBOXADM$COL_STATE)}</th>
            <th className="py-2 pr-3">{t(I18nKey.SBOXADM$COL_RESOURCES)}</th>
            <th className="py-2 pr-3">{t(I18nKey.SBOXADM$COL_ACTIVE)}</th>
            <th className="py-2" />
          </tr>
        </thead>
        <tbody>
          {data.map((instance) => (
            <tr
              key={instance.conversation_id}
              data-testid="sandbox-instance"
              data-conversation-id={instance.conversation_id}
              data-state={instance.state}
              className="border-t border-border"
            >
              <td className="py-2 pr-3">{instance.owner}</td>
              <td className="py-2 pr-3 wrap-anywhere">
                {instance.title ?? instance.conversation_id}
              </td>
              <td className="py-2 pr-3">
                {instance.state} · {instance.execution_status}
              </td>
              <td
                className="py-2 pr-3"
                data-testid="sandbox-instance-resources"
              >
                {instance.cpu_millicores != null &&
                instance.memory_mib != null &&
                instance.pids_limit != null
                  ? t(I18nKey.SBOX$LIMITS, {
                      cpu: instance.cpu_millicores,
                      memory: instance.memory_mib,
                      pids: instance.pids_limit,
                    })
                  : "—"}
              </td>
              <td className="py-2 pr-3">{when(instance.last_active_at)}</td>
              <td className="py-2 text-right">
                <BrandButton
                  type="button"
                  variant="danger"
                  testId="sandbox-instance-stop"
                  onClick={() => setStopping(instance)}
                >
                  {t(I18nKey.SBOXADM$STOP)}
                </BrandButton>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {stopping ? (
        <ConfirmationModal
          text={t(I18nKey.SBOXADM$STOP_CONFIRM, {
            title: stopping.title ?? stopping.conversation_id,
          })}
          isConfirming={stop.isPending}
          onCancel={() => setStopping(null)}
          onConfirm={() =>
            stop.mutate(stopping.conversation_id, {
              onSuccess: () => setStopping(null),
              onError: (error) => {
                setStopping(null);
                displayApiErrorToast(error, t(I18nKey.ERROR$GENERIC));
              },
            })
          }
        />
      ) : null}
    </div>
  );
}
