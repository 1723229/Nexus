import type {
  EndpointAgent,
  ModelEndpoint,
  ModelEndpointInput,
  ModelEndpointPatch,
} from "#/api/model-endpoint-service/model-endpoint-service.api";

export interface ModelEndpointFormValues {
  agent_kind: EndpointAgent;
  name: string;
  /** Empty when editing keeps the stored key. */
  api_key: string;
  base_url: string;
  default_model: string;
  /** Comma separated. */
  models: string;
  enabled: boolean;
  is_default: boolean;
}

export type ModelEndpointFormError = "name" | "key";

export function emptyEndpointForm(): ModelEndpointFormValues {
  return {
    agent_kind: "claude-code",
    name: "",
    api_key: "",
    base_url: "",
    default_model: "",
    models: "",
    enabled: true,
    is_default: false,
  };
}

export function formFromEndpoint(
  endpoint: ModelEndpoint,
): ModelEndpointFormValues {
  return {
    agent_kind: endpoint.agent_kind,
    name: endpoint.name,
    api_key: "",
    base_url: endpoint.base_url,
    default_model: endpoint.default_model ?? "",
    models: endpoint.models.join(", "),
    enabled: endpoint.enabled,
    is_default: endpoint.is_default,
  };
}

export function parseModels(text: string): string[] {
  return text
    .split(",")
    .map((name) => name.trim())
    .filter((name) => name !== "");
}

/** A new endpoint needs a key; an edited one keeps its own when none is typed. */
export function validateEndpointForm(
  values: ModelEndpointFormValues,
  editing: boolean,
): ModelEndpointFormError | null {
  if (values.name.trim() === "") return "name";
  if (!editing && values.api_key.trim() === "") return "key";
  return null;
}

export function buildEndpointInput(
  values: ModelEndpointFormValues,
): ModelEndpointInput {
  return {
    agent_kind: values.agent_kind,
    name: values.name.trim(),
    api_key: values.api_key.trim(),
    base_url: values.base_url.trim(),
    default_model: values.default_model.trim() || null,
    models: parseModels(values.models),
    enabled: values.enabled,
    is_default: values.is_default,
  };
}

/** Only what differs; the stored key is left alone unless a new one was typed. */
export function buildEndpointPatch(
  endpoint: ModelEndpoint,
  values: ModelEndpointFormValues,
): ModelEndpointPatch {
  const next = buildEndpointInput(values);
  const patch: ModelEndpointPatch = {};
  if (next.name !== endpoint.name) patch.name = next.name;
  if (next.api_key !== "") patch.api_key = next.api_key;
  if (next.base_url !== endpoint.base_url) patch.base_url = next.base_url;
  if (next.default_model !== endpoint.default_model)
    patch.default_model = next.default_model;
  if (next.models.join("\n") !== endpoint.models.join("\n"))
    patch.models = next.models;
  if (next.enabled !== endpoint.enabled) patch.enabled = next.enabled;
  if (next.is_default !== endpoint.is_default)
    patch.is_default = next.is_default;
  return patch;
}
