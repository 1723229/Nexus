import { I18nKey } from "#/i18n/declaration";
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { Check, ChevronDown, RefreshCw, Terminal } from "lucide-react";
import { HttpError } from "@nexus/client";
import { modelApi, type Route } from "#/api/model-routing";
import { useCurrentUser } from "#/hooks/query/use-current-user";
import { QueryFeedback } from "#/components/shared/query-feedback";
import { ModelManagementNavigation } from "#/components/features/settings/model-management-navigation";
import { BrandButton } from "#/components/features/settings/brand-button";
import { formControlFieldClassName } from "#/utils/form-control-classes";

const executorKey = ["model-routing", "executors"];

export default function Executors() {
  const { t, i18n } = useTranslation("nexus");
  const query = useQueryClient();
  const admin = useCurrentUser().data?.is_superuser === true;
  const executors = useQuery({
    queryKey: executorKey,
    queryFn: modelApi.executors,
    enabled: admin,
    retry: false,
  });
  const policy = useQuery({
    queryKey: ["model-routing", "policy"],
    queryFn: modelApi.policy,
    enabled: admin,
  });
  const routes = useQuery({
    queryKey: ["model-routing", "global", "routes"],
    queryFn: () => modelApi.routes("global"),
    enabled: admin,
  });
  const providers = useQuery({
    queryKey: ["model-routing", "global", "providers"],
    queryFn: () => modelApi.providers("global"),
    enabled: admin,
  });
  const [selected, setSelected] = useState<Record<string, number>>({});
  const [expandedId, setExpandedId] = useState<string | null>(null);
  const [feedback, setFeedback] = useState<{
    id: string;
    text: string;
    error: boolean;
  } | null>(null);
  const refresh = useMutation({
    meta: { disableToast: true },
    mutationFn: modelApi.rescan,
    onSuccess: (items) => query.setQueryData(executorKey, items),
  });
  const controls = useMutation({
    meta: { disableToast: true },
    mutationFn: async ({
      id,
      route,
      action,
    }: {
      id: string;
      route: Route;
      action: "test" | "activate";
    }) => {
      if (action === "test") await modelApi.probe(route, id);
      else await modelApi.selectExecutor(id, policy.data!.revision, route.id);
    },
    onMutate: () => setFeedback(null),
    onSuccess: (_, input) =>
      setFeedback({
        id: input.id,
        text: t(
          input.action === "test"
            ? I18nKey.MODEL$VERIFIED
            : I18nKey.MODEL$ACTIVE,
        ),
        error: false,
      }),
    onError: (error, input) =>
      setFeedback({
        id: input.id,
        text:
          error instanceof HttpError
            ? (error.detail ?? t(I18nKey.MODEL$ACTION_FAILED))
            : t(I18nKey.MODEL$ACTION_FAILED),
        error: true,
      }),
    onSettled: () => query.invalidateQueries({ queryKey: ["model-routing"] }),
  });
  if (!admin) return null;
  const loading = [executors, policy, routes, providers];
  if (!executors.data || !policy.data || !routes.data || !providers.data)
    return (
      <>
        <ModelManagementNavigation />
        <QueryFeedback
          onRetry={
            loading.some((q) => q.isError)
              ? () => loading.forEach((q) => void q.refetch())
              : undefined
          }
        />
      </>
    );
  const active = routes.data.items.find(
    (r) => r.id === policy.data.active_route_id,
  );
  const activeProvider = providers.data.find(
    (p) => p.id === active?.provider_id,
  );
  const activeExecutor = executors.data.find(
    (ex) => ex.id === policy.data.executor_id,
  );
  const busy = refresh.isPending || controls.isPending;
  const installed = executors.data.filter((ex) => ex.installed).length;
  return (
    <>
      <ModelManagementNavigation />
      <section
        className="grid min-w-0 gap-2 text-sm"
        data-testid="executor-settings"
      >
        <div className="mb-3 rounded-lg border border-contrast/10 bg-surface-raised px-4 py-3">
          <p className="mr-3 inline text-xs font-semibold text-contrast">
            {t(I18nKey.MODEL$EFFECTIVE)}
          </p>
          <p className="inline font-semibold text-contrast">
            {active
              ? [activeExecutor?.name, active.model].filter(Boolean).join(" · ")
              : t(I18nKey.MODEL$NONE)}
          </p>
          {activeProvider && (
            <p className="mt-1 break-all text-xs text-tertiary-light">
              {activeProvider.name} ·{" "}
              {activeProvider.base_url || t(I18nKey.MODEL$VENDOR_DEFAULT)}
            </p>
          )}
        </div>
        <div className="flex items-center justify-between gap-3">
          <h2 className="font-semibold">
            {t(I18nKey.EXECUTOR$INSTALLED_COUNT, { count: installed })}
          </h2>
          <BrandButton
            type="button"
            variant="secondary"
            testId="executor-rescan"
            isDisabled={busy}
            aria-busy={refresh.isPending}
            className="h-8 min-h-8 rounded-full border-transparent bg-surface-raised text-xs"
            startContent={<RefreshCw size={13} aria-hidden />}
            onClick={() => refresh.mutate()}
          >
            {t(
              refresh.isPending
                ? I18nKey.MODEL$LOADING
                : I18nKey.EXECUTOR$RESCAN,
            )}
          </BrandButton>
        </div>
        {refresh.isError && (
          <p role="alert" className="text-feedback-error">
            {refresh.error instanceof HttpError
              ? refresh.error.detail
              : t(I18nKey.MODEL$ACTION_FAILED)}
          </p>
        )}
        {refresh.isSuccess && refresh.data?.[0]?.scanned_at && (
          <p
            role="status"
            aria-live="polite"
            className="-mt-3 text-xs text-tertiary-light"
          >
            {t(I18nKey.EXECUTOR$SCANNED, {
              time: new Date(refresh.data[0].scanned_at).toLocaleTimeString(
                i18n.language,
              ),
            })}
          </p>
        )}
        {[...executors.data]
          .sort(
            (a, b) =>
              Number(b.id === activeExecutor?.id) -
              Number(a.id === activeExecutor?.id),
          )
          .map((item) => {
            const compatible = routes.data!.items.filter((r) =>
              item.protocols.includes(
                providers.data!.find((p) => p.id === r.provider_id)?.protocol ??
                  "",
              ),
            );
            const route =
              compatible.find((r) => r.id === selected[item.id]) ??
              compatible.find((r) => r.active) ??
              compatible.find((r) => r.tested_executor === item.id) ??
              compatible[0];
            const current = item.id === policy.data!.executor_id;
            const expanded =
              item.id ===
              (expandedId ?? activeExecutor?.id ?? executors.data[0]?.id);
            const tested = route?.tested_executor === item.id && route.verified;
            const status = feedback?.id === item.id ? feedback : null;
            return (
              <article
                key={item.id}
                data-testid={`executor-${item.id}`}
                className={`min-w-0 rounded-2xl border bg-contrast/3 ${current ? "border-feedback-success" : "border-transparent"}`}
              >
                <button
                  type="button"
                  aria-expanded={expanded}
                  aria-controls={`executor-detail-${item.id}`}
                  onClick={() => setExpandedId(expanded ? "" : item.id)}
                  className="flex w-full items-center gap-3 rounded-2xl px-4 py-3 text-left hover:bg-contrast/3"
                >
                  <span className="grid size-9 shrink-0 place-items-center rounded-xl bg-canvas-base text-contrast">
                    <Terminal size={19} aria-hidden />
                  </span>
                  <span className="min-w-0 flex-1">
                    <span className="flex flex-wrap items-center gap-2 font-semibold text-contrast">
                      {item.name}
                      {current && (
                        <span className="inline-flex items-center gap-1 rounded-full border border-feedback-success/35 bg-feedback-success/8 px-2 py-0.5 text-xs font-medium text-feedback-success">
                          <Check size={12} aria-hidden />{" "}
                          {t(I18nKey.MODEL$ACTIVE)}
                        </span>
                      )}
                    </span>
                    <span className="mt-0.5 block text-xs text-muted">
                      {item.installed
                        ? [
                            item.cli_version && `CLI ${item.cli_version}`,
                            item.adapter_version &&
                              `ACP ${item.adapter_version}`,
                          ]
                            .filter(Boolean)
                            .join(" · ")
                        : t(I18nKey.EXECUTOR$MISSING)}
                    </span>
                    {route && (
                      <span className="block truncate text-xs text-muted">
                        {route.model}
                      </span>
                    )}
                  </span>
                  <ChevronDown
                    size={15}
                    aria-hidden
                    className={
                      expanded ? "rotate-180 text-muted" : "text-muted"
                    }
                  />
                </button>
                <div
                  id={`executor-detail-${item.id}`}
                  hidden={!expanded}
                  className="px-4 pb-4"
                >
                  <p className="break-all text-xs text-tertiary-light">
                    {item.protocols.join(", ")} ·{" "}
                    <span title={item.image_digest}>
                      {item.image_digest.slice(0, 19)}
                    </span>
                  </p>
                  {item.installed && (
                    <div className="mt-4 flex flex-wrap items-end gap-2">
                      <label className="w-full text-xs text-tertiary-light">
                        {t(I18nKey.MODEL$MODEL_ID)}
                        <select
                          className={`${formControlFieldClassName} mt-1`}
                          disabled={busy || !compatible.length}
                          value={route?.id ?? ""}
                          onChange={(e) => {
                            setSelected({
                              ...selected,
                              [item.id]: Number(e.target.value),
                            });
                            setFeedback(null);
                          }}
                        >
                          {!compatible.length && (
                            <option value="">{t(I18nKey.MODEL$NONE)}</option>
                          )}
                          {compatible.map((r) => (
                            <option key={r.id} value={r.id}>
                              {r.model} ·{" "}
                              {
                                providers.data!.find(
                                  (p) => p.id === r.provider_id,
                                )?.name
                              }
                            </option>
                          ))}
                        </select>
                      </label>
                      <BrandButton
                        type="button"
                        variant="secondary"
                        className="rounded-full"
                        isDisabled={busy}
                        onClick={() => {
                          if (route)
                            controls.mutate({
                              id: item.id,
                              route,
                              action: "test",
                            });
                          else
                            setFeedback({
                              id: item.id,
                              text: t(I18nKey.EXECUTOR$NO_MODEL),
                              error: true,
                            });
                        }}
                      >
                        {t(
                          controls.isPending &&
                            !status &&
                            controls.variables?.id === item.id &&
                            controls.variables.action === "test"
                            ? I18nKey.MODEL$TESTING
                            : I18nKey.MODEL$TEST,
                        )}
                      </BrandButton>
                      <BrandButton
                        type="button"
                        variant="primary"
                        className="rounded-full"
                        isDisabled={
                          busy ||
                          !route ||
                          !tested ||
                          (current && active?.id === route.id)
                        }
                        onClick={() =>
                          route &&
                          controls.mutate({
                            id: item.id,
                            route,
                            action: "activate",
                          })
                        }
                      >
                        {t(I18nKey.MODEL$ACTIVATE)}
                      </BrandButton>
                    </div>
                  )}
                  {status && (
                    <p
                      role={status.error ? "alert" : "status"}
                      className={`mt-3 text-sm ${status.error ? "text-feedback-error" : "text-tertiary-light"}`}
                    >
                      {status.text}
                    </p>
                  )}
                </div>
              </article>
            );
          })}
      </section>
    </>
  );
}
