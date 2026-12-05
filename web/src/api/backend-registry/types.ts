export type BackendKind = "local";
export type BackendAuthMode = "api-key" | "cookie";

export interface Backend {
  id: string;
  name: string;
  host: string;
  apiKey: string;
  kind: BackendKind;
  authMode?: BackendAuthMode;
  /** Changes whenever connection credentials change, invalidating keyed data. */
  connectionRevision?: number;
}

export interface BackendSelection {
  backendId: string;
}

export interface ResolvedActiveBackend {
  backend: Backend;
}
