import { I18nKey } from "#/i18n/declaration";
import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { HttpError } from "@nexus/client";
import { Plus, Server } from "lucide-react";
import {
  modelApi,
  type Provider,
  type Route,
  type Scope,
} from "#/api/model-routing";
import { BrandButton } from "#/components/features/settings/brand-button";
import { ConfirmationModal } from "#/components/shared/modals/confirmation-modal";
import { QueryFeedback } from "#/components/shared/query-feedback";
import { useModelStatus } from "#/hooks/query/use-model-status";
import { formControlFieldClassName } from "#/utils/form-control-classes";

const providerPresets = [
  {
    name: "Anthropic",
    protocol: "anthropic-messages",
    url: "https://api.anthropic.com",
  },
  {
    name: "OpenAI",
    protocol: "openai-responses",
    url: "https://api.openai.com/v1",
  },
];
const providerPillClassName =
  "max-w-full truncate rounded-full border border-contrast/15 px-3.5 py-2 text-xs font-medium text-muted hover:bg-surface-raised aria-pressed:bg-contrast aria-pressed:text-contrast-foreground";

export function ModelRouting({ scope }: { scope: Scope }) {
  const { t } = useTranslation("nexus");
  const query = useQueryClient();
  const providers = useQuery({
    queryKey: ["model-routing", scope, "providers"],
    queryFn: () => modelApi.providers(scope),
  });
  const routes = useQuery({
    queryKey: ["model-routing", scope, "routes"],
    queryFn: () => modelApi.routes(scope),
  });
  const effective = useModelStatus(scope === "personal");
  const executors = useQuery({
    queryKey: ["model-routing", "executors"],
    queryFn: modelApi.executors,
    enabled: scope === "global",
  });
  const [probeTargets, setProbeTargets] = useState<Record<number, string>>({});
  const [selectedProviderId, setSelectedProviderId] = useState<number | null>(
    null,
  );
  const [preset, setPreset] = useState<(typeof providerPresets)[number] | null>(
    null,
  );
  const [providerEdit, setProviderEdit] = useState<Provider | "new" | null>(
    null,
  );
  const [routeEdit, setRouteEdit] = useState<{
    provider: Provider;
    route?: Route;
  } | null>(null);
  const [removing, setRemoving] = useState<Provider | Route | null>(null);
  const [running, setRunning] = useState("");
  const [error, setError] = useState("");
  const [catalog, setCatalog] = useState<string[]>([]);
  const [catalogLoaded, setCatalogLoaded] = useState(false);
  async function act(label: string, action: () => Promise<unknown>) {
    setRunning(label);
    setError("");
    try {
      await action();
    } catch (reason) {
      setError(
        reason instanceof HttpError
          ? (reason.detail ?? reason.message)
          : t(I18nKey.MODEL$ACTION_FAILED),
      );
    } finally {
      await query.invalidateQueries({ queryKey: ["model-routing"] });
      setRunning("");
    }
  }
  const openRoute = (provider: Provider, route?: Route) => {
    setError("");
    setCatalog([]);
    setCatalogLoaded(false);
    setProviderEdit(null);
    setRouteEdit({ provider, route });
  };
  const openNewProvider = (
    template: (typeof providerPresets)[number] | null,
  ) => {
    setRouteEdit(null);
    setPreset(template);
    setProviderEdit("new");
    setError("");
  };
  if (!providers.data || !routes.data)
    return (
      <QueryFeedback
        onRetry={
          providers.isError || routes.isError
            ? () => {
                void providers.refetch();
                void routes.refetch();
              }
            : undefined
        }
      />
    );
  const submitProvider = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const form = new FormData(e.currentTarget);
    const fields = {
      name: String(form.get("name")).trim(),
      protocol: String(form.get("protocol")),
      base_url: String(form.get("url")).trim(),
    };
    const key = String(form.get("api_key")).trim();
    await act("save", async () => {
      if (!providerEdit) return;
      const saved =
        providerEdit === "new"
          ? await modelApi.create(fields, key, scope)
          : await modelApi.update(providerEdit, fields, key);
      setProviderEdit(null);
      if (providerEdit === "new") {
        setSelectedProviderId(saved.id);
        openRoute(saved);
      }
    });
  };
  const submitRoute = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    if (!routeEdit) return;
    const model = String(new FormData(e.currentTarget).get("model")).trim();
    await act("save", async () => {
      if (routeEdit.route) await modelApi.updateRoute(routeEdit.route, model);
      else await modelApi.addRoute(routeEdit.provider.id, model);
      setRouteEdit(null);
    });
  };
  const current =
    scope === "personal"
      ? effective.data?.model
      : routes.data.items.find((r) => r.active)?.model;
  const held =
    scope === "personal" &&
    routes.data.items.some((r) => r.active && !r.verified);
  const activeProviderId = routes.data.items.find(
    (route) => route.active,
  )?.provider_id;
  const activeProvider = providers.data.find((p) => p.id === activeProviderId);
  const provider =
    providers.data.find((p) => p.id === selectedProviderId) ??
    activeProvider ??
    providers.data[0];
  return (
    <section
      data-testid={`${scope}-model-settings`}
      className="flex min-w-0 flex-col gap-4 text-sm"
    >
      <div className="rounded-lg border border-contrast/10 bg-surface-raised px-4 py-3">
        <p className="mr-3 inline text-xs font-semibold text-contrast">
          {t(I18nKey.MODEL$EFFECTIVE)}
        </p>
        <p className="inline break-all font-semibold text-contrast">
          {current || t(I18nKey.MODEL$NONE)}
        </p>
        {scope === "global" && activeProvider && (
          <p className="mt-1 break-all text-xs text-muted">
            {activeProvider.name} ·{" "}
            {activeProvider.base_url || t(I18nKey.MODEL$VENDOR_DEFAULT)}
          </p>
        )}
        {held && (
          <p className="mt-1 text-tertiary-light">{t(I18nKey.MODEL$BLOCKED)}</p>
        )}
        {scope === "personal" && current && (
          <p className="mt-1 text-xs text-muted">
            {t(
              effective.data?.source === "global"
                ? I18nKey.MODEL$GLOBAL_FALLBACK
                : I18nKey.MODEL$PERSONAL_ACTIVE,
            )}
          </p>
        )}
      </div>
      <div className="flex items-center justify-between gap-3">
        <h2 className="font-semibold">{t(I18nKey.MODEL$PROVIDERS)}</h2>
        <BrandButton
          variant="primary"
          type="button"
          startContent={<Plus size={14} aria-hidden />}
          className="rounded-full text-xs"
          isDisabled={!!running}
          onClick={() => openNewProvider(null)}
        >
          {t(I18nKey.MODEL$ADD_PROVIDER)}
        </BrandButton>
      </div>
      {(!providers.data.length || providerEdit === "new") && (
        <div
          className="flex flex-wrap gap-1.5"
          role="group"
          aria-label={t(I18nKey.MODEL$PROTOCOL)}
        >
          {providerPresets
            .filter((item) => routes.data!.protocols.includes(item.protocol))
            .map((item) => (
              <button
                key={item.name}
                type="button"
                disabled={!!running}
                aria-pressed={providerEdit === "new" && preset === item}
                className={providerPillClassName}
                onClick={() => openNewProvider(item)}
              >
                {item.name}
              </button>
            ))}
        </div>
      )}
      {providers.data.length > 1 && (
        <div
          role="group"
          aria-label={t(I18nKey.MODEL$PROVIDERS)}
          className="flex flex-wrap gap-1.5"
        >
          {providers.data.map((item) => (
            <button
              type="button"
              key={item.id}
              disabled={!!running}
              aria-pressed={provider?.id === item.id && providerEdit !== "new"}
              className={providerPillClassName}
              onClick={() => {
                setSelectedProviderId(item.id);
                setProviderEdit(null);
                setRouteEdit(null);
                setError("");
              }}
            >
              {item.name}
            </button>
          ))}
        </div>
      )}
      {error && (
        <p role="alert" className="text-feedback-error">
          {error}
        </p>
      )}
      {providerEdit && (
        <form
          key={
            providerEdit === "new"
              ? `new-${preset?.name ?? ""}`
              : providerEdit.id
          }
          onSubmit={submitProvider}
          className="grid gap-4 rounded-xl bg-contrast/3 p-5 [&_label]:grid [&_label]:gap-1.5 [&_label]:text-xs [&_label]:font-medium [&_input]:bg-canvas-base [&_select]:bg-canvas-base"
        >
          <h3 className="font-semibold text-contrast">
            {providerEdit === "new"
              ? t(I18nKey.MODEL$ADD_PROVIDER)
              : providerEdit.name}
          </h3>
          <label>
            {t(I18nKey.MODEL$PROVIDER_NAME)}
            <input
              required
              name="name"
              maxLength={100}
              defaultValue={
                providerEdit === "new" ? preset?.name : providerEdit.name
              }
              className={formControlFieldClassName}
            />
          </label>
          <label>
            {t(I18nKey.MODEL$PROTOCOL)}
            <select
              name="protocol"
              defaultValue={
                providerEdit === "new"
                  ? (preset?.protocol ?? routes.data.protocols[0])
                  : providerEdit.protocol
              }
              className={formControlFieldClassName}
            >
              {providerEdit !== "new" &&
                !routes.data.protocols.includes(providerEdit.protocol) && (
                  <option disabled value={providerEdit.protocol}>
                    {providerEdit.protocol}
                  </option>
                )}
              {routes.data.protocols.map((p) => (
                <option key={p}>{p}</option>
              ))}
            </select>
          </label>
          <label>
            {t(I18nKey.MODEL$ENDPOINT)}
            <input
              type="url"
              name="url"
              maxLength={300}
              defaultValue={
                providerEdit === "new" ? preset?.url : providerEdit.base_url
              }
              className={formControlFieldClassName}
            />
          </label>
          <label>
            {t(I18nKey.MODEL$KEY)}
            <input
              type="password"
              name="api_key"
              required={providerEdit === "new"}
              autoComplete="new-password"
              placeholder={
                providerEdit === "new" ? "" : t(I18nKey.MODEL$KEEP_KEY)
              }
              className={formControlFieldClassName}
            />
          </label>
          <div className="flex gap-2">
            <BrandButton type="submit" variant="primary" isDisabled={!!running}>
              {t(I18nKey.MODEL$SAVE)}
            </BrandButton>
            <BrandButton
              type="button"
              variant="tertiary"
              isDisabled={!!running}
              onClick={() => setProviderEdit(null)}
            >
              {t(I18nKey.MODEL$CANCEL)}
            </BrandButton>
          </div>
        </form>
      )}
      {!providers.data.length && !providerEdit && (
        <div className="flex min-h-28 items-center justify-center gap-2 rounded-xl bg-contrast/3 px-4 text-muted">
          <Server size={16} aria-hidden />
          <p>{t(I18nKey.MODEL$NO_PROVIDERS)}</p>
        </div>
      )}
      {provider && !providerEdit && (
        <section
          key={provider.id}
          data-provider-id={provider.id}
          className="min-w-0 rounded-xl bg-contrast/3"
        >
          <header className="flex flex-wrap items-start justify-between gap-3 px-4 py-4">
            <div className="min-w-0">
              <h3 className="break-words font-semibold">{provider.name}</h3>
              <p className="mt-1 break-all text-xs text-tertiary-light">
                {provider.protocol} ·{" "}
                {provider.base_url || t(I18nKey.MODEL$VENDOR_DEFAULT)}
              </p>
            </div>
            <div className="flex gap-1 text-xs [&_button]:rounded-full [&_button]:border [&_button]:border-contrast/15 [&_button]:px-2.5 [&_button]:py-1 hover:[&_button]:bg-surface-raised">
              <button
                disabled={!!running}
                onClick={() => {
                  setRouteEdit(null);
                  setProviderEdit(provider);
                }}
              >
                {t(I18nKey.MODEL$EDIT)}
              </button>
              <button
                disabled={!!running}
                onClick={() => setRemoving(provider)}
              >
                {t(I18nKey.MODEL$REMOVE)}
              </button>
            </div>
          </header>
          {scope === "personal" &&
            !routes.data!.protocols.includes(provider.protocol) && (
              <p
                className="px-4 py-2 text-xs text-tertiary-light"
                role="status"
              >
                {t(I18nKey.MODEL$POLICY_PROTOCOL, {
                  protocol: routes.data!.protocols.join(", "),
                })}
              </p>
            )}
          {routes
            .data!.items.filter((r) => r.provider_id === provider.id)
            .map((route) => (
              <div
                key={route.id}
                data-model-route-id={route.id}
                className="mx-4 flex flex-wrap items-center justify-between gap-3 border-t border-contrast/10 py-3"
              >
                <div>
                  <p className="break-all font-mono">{route.model}</p>
                  <p className="text-xs text-tertiary-light">
                    {t(
                      route.active
                        ? I18nKey.MODEL$ACTIVE
                        : route.verified
                          ? I18nKey.MODEL$VERIFIED
                          : I18nKey.MODEL$UNTESTED,
                    )}
                  </p>
                </div>
                <div className="flex flex-wrap items-center gap-1 text-xs [&_button]:rounded-full [&_button]:px-2.5 [&_button]:py-1.5 [&_button:disabled]:opacity-45 [&_button:enabled:hover]:bg-surface-raised">
                  {scope === "global" &&
                    (executors.data?.filter((e) =>
                      e.protocols.includes(provider.protocol),
                    ).length ?? 0) > 1 && (
                      <select
                        aria-label={t(I18nKey.ACCOUNT$EXECUTORS)}
                        value={probeTargets[route.id] ?? ""}
                        onChange={(event) =>
                          setProbeTargets({
                            ...probeTargets,
                            [route.id]: event.target.value,
                          })
                        }
                      >
                        <option value="">{t(I18nKey.SBOX$PICK_DEFAULT)}</option>
                        {executors.data
                          ?.filter((e) =>
                            e.protocols.includes(provider.protocol),
                          )
                          .map((ex) => (
                            <option key={ex.id} value={ex.id}>
                              {ex.name}
                            </option>
                          ))}
                      </select>
                    )}
                  <button
                    disabled={
                      !!running ||
                      !routes.data!.protocols.includes(provider.protocol)
                    }
                    onClick={() =>
                      void act(`probe-${route.id}`, () =>
                        modelApi.probe(route, probeTargets[route.id]),
                      )
                    }
                  >
                    {t(
                      running === `probe-${route.id}`
                        ? I18nKey.MODEL$TESTING
                        : I18nKey.MODEL$TEST,
                    )}
                  </button>
                  {route.active && (
                    <button
                      disabled={!!running}
                      onClick={() =>
                        void act("deactivate", () =>
                          modelApi.deactivate(
                            route,
                            routes.data!.policy_revision,
                          ),
                        )
                      }
                    >
                      {t(
                        scope === "personal"
                          ? I18nKey.MODEL$USE_GLOBAL
                          : I18nKey.MODEL$DEACTIVATE,
                      )}
                    </button>
                  )}
                  <button
                    disabled={!!running || !route.verified || route.active}
                    className="disabled:opacity-45"
                    onClick={() =>
                      void act("activate", () =>
                        modelApi.activate(route, routes.data!.policy_revision),
                      )
                    }
                  >
                    {t(I18nKey.MODEL$ACTIVATE)}
                  </button>
                  <button
                    disabled={!!running}
                    onClick={() => openRoute(provider, route)}
                  >
                    {t(I18nKey.MODEL$EDIT)}
                  </button>
                  <button
                    disabled={!!running}
                    onClick={() => setRemoving(route)}
                  >
                    {t(I18nKey.MODEL$REMOVE)}
                  </button>
                </div>
              </div>
            ))}
          {routeEdit?.provider.id === provider.id ? (
            <form
              key={routeEdit.route?.id ?? "new"}
              onSubmit={submitRoute}
              className="grid gap-3 border-t border-contrast/10 p-4 [&_label]:grid [&_label]:gap-1.5 [&_input]:bg-canvas-base"
            >
              <label>
                {t(I18nKey.MODEL$MODEL_ID)}
                <input
                  name="model"
                  maxLength={200}
                  required
                  defaultValue={routeEdit.route?.model}
                  list="provider-models"
                  className={formControlFieldClassName}
                />
              </label>
              <datalist id="provider-models">
                {catalog.map((model) => (
                  <option key={model}>{model}</option>
                ))}
              </datalist>
              <div className="flex flex-wrap gap-2">
                <BrandButton
                  type="button"
                  variant="secondary"
                  isDisabled={!!running}
                  onClick={() =>
                    void act("catalog", async () => {
                      setCatalog((await modelApi.catalog(provider.id)).models);
                      setCatalogLoaded(true);
                    })
                  }
                >
                  {t(
                    running === "catalog"
                      ? I18nKey.MODEL$LOADING
                      : I18nKey.MODEL$CATALOG,
                  )}
                </BrandButton>
                <BrandButton
                  type="submit"
                  variant="primary"
                  isDisabled={!!running}
                >
                  {t(I18nKey.MODEL$SAVE)}
                </BrandButton>
                <BrandButton
                  type="button"
                  variant="tertiary"
                  isDisabled={!!running}
                  onClick={() => setRouteEdit(null)}
                >
                  {t(I18nKey.MODEL$CANCEL)}
                </BrandButton>
              </div>
              {catalogLoaded && (
                <p role="status" className="text-xs text-tertiary-light">
                  {t(I18nKey.MODEL$CATALOG_COUNT, { count: catalog.length })}
                </p>
              )}
            </form>
          ) : (
            <button
              className="flex w-full items-center gap-2 rounded-b-xl border-t border-contrast/10 px-4 py-3 text-left text-xs font-medium hover:bg-surface-raised disabled:opacity-45"
              disabled={
                !!running || !routes.data!.protocols.includes(provider.protocol)
              }
              onClick={() => openRoute(provider)}
            >
              <Plus size={14} aria-hidden /> {t(I18nKey.MODEL$ADD_MODEL)}
            </button>
          )}
        </section>
      )}
      {removing && (
        <ConfirmationModal
          text={t(I18nKey.MODEL$REVOKE, {
            name: "model" in removing ? removing.model : removing.name,
          })}
          isConfirming={!!running}
          onCancel={() => setRemoving(null)}
          onConfirm={() =>
            void act("remove", async () => {
              if ("model" in removing) await modelApi.removeRoute(removing);
              else await modelApi.remove(removing);
              setRemoving(null);
              setRouteEdit(null);
              setProviderEdit(null);
            })
          }
        />
      )}
    </section>
  );
}
