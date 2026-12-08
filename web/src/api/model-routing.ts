import { AgentServerClient } from "@nexus/client/clients";
import type { ACPEffortOption } from "@nexus/client";
import { getAgentServerClientOptions } from "./agent-server-client-options";

export type Scope = "personal" | "global";
export interface ProviderFields {
  name: string;
  protocol: string;
  base_url: string;
}
export interface Provider extends ProviderFields {
  id: number;
  scope: Scope;
  has_api_key: boolean;
  revision: number;
}
export interface Route {
  id: number;
  model: string;
  provider_id: number;
  revision: number;
  verified: boolean;
  active: boolean;
  tested_at: string | null;
  tested_executor?: string | null;
}
export interface Executor {
  installed: boolean;
  adapter_version: string | null;
  cli_version: string | null;
  image_digest: string;
  scanned_at: string;
  id: string;
  name: string;
  protocols: string[];
}
interface Policy {
  executor_id: string;
  revision: number;
  active_route_id: number | null;
}
interface RouteList {
  items: Route[];
  policy_revision: number;
  protocols: string[];
}
interface EffectiveModel {
  source: Scope | "none";
  model: string | null;
  effort?: {
    current_effort: string | null;
    available_efforts: ACPEffortOption[];
  } | null;
}
const client = () =>
  new AgentServerClient(getAgentServerClientOptions({ timeout: 190_000 }));
export const modelApi = {
  effective: () => client().get<EffectiveModel>("/api/model-routes/effective"),
  providers: (scope: Scope) =>
    client().get<Provider[]>(`/api/model-providers?scope=${scope}`),
  routes: (scope: Scope) =>
    client().get<RouteList>(`/api/model-routes?scope=${scope}`),
  executors: () => client().get<Executor[]>("/api/executors"),
  rescan: () => client().post<Executor[]>("/api/executors/rescan"),
  policy: () => client().get<Policy>("/api/execution-policy"),
  selectExecutor: (id: string, revision: number, routeId?: number) =>
    client().put<Policy>("/api/execution-policy", {
      executor_id: id,
      expected_revision: revision,
      route_id: routeId,
    }),
  create: (fields: ProviderFields, api_key: string, scope: Scope) =>
    client().post<Provider>("/api/model-providers", {
      ...fields,
      api_key,
      scope,
    }),
  update: (provider: Provider, fields: ProviderFields, key: string) =>
    client().put<Provider>(`/api/model-providers/${provider.id}`, {
      ...fields,
      expected_revision: provider.revision,
      ...(key ? { api_key: key } : {}),
    }),
  remove: (provider: Provider) =>
    client().delete(
      `/api/model-providers/${provider.id}?expected_revision=${provider.revision}`,
    ),
  catalog: (id: number) =>
    client().post<{ models: string[] }>(`/api/model-providers/${id}/catalog`),
  addRoute: (provider_id: number, model: string) =>
    client().post<Route>("/api/model-routes", { provider_id, model }),
  updateRoute: (route: Route, model: string) =>
    client().put<Route>(`/api/model-routes/${route.id}`, {
      model,
      expected_revision: route.revision,
    }),
  removeRoute: (route: Route) =>
    client().delete(
      `/api/model-routes/${route.id}?expected_revision=${route.revision}`,
    ),
  probe: (route: Route, executorId?: string) =>
    client().post<Route>(`/api/model-routes/${route.id}/probe`, {
      expected_revision: route.revision,
      ...(executorId ? { executor_id: executorId } : {}),
    }),
  deactivate: (route: Route, revision: number) =>
    client().post(`/api/model-routes/${route.id}/deactivate`, {
      expected_revision: route.revision,
      expected_policy_revision: revision,
    }),
  activate: (route: Route, revision: number) =>
    client().post<Route>(`/api/model-routes/${route.id}/activate`, {
      expected_revision: route.revision,
      expected_policy_revision: revision,
    }),
};
