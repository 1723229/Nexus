import {
  getAgentServerBaseUrl,
  getAgentServerSessionApiKey,
} from "../agent-server-config";
import type { Backend } from "./types";

/**
 * Stable id for the seeded default local backend that is auto-registered in
 * the backend registry when the launcher provides both a backend host and
 * API key. After seeding, this backend is a normal registered entry — the
 * user can rename it, edit its host/api key, or remove it like any other
 * backend.
 */
export const SEEDED_DEFAULT_BACKEND_ID = "default-local";

export const DEFAULT_LOCAL_BACKEND_NAME = "Local";

/**
 * Construct the default local backend from environment/runtime config.
 * Returns null unless a backend location is available; the key is optional.
 *
 * Used as the seed entry written to `nexus-backends` on first load;
 * if it returns null, onboarding is responsible for collecting backend
 * connection details from the user.
 */
export function makeDefaultLocalBackend(): Backend | null {
  const host = getAgentServerBaseUrl();
  if (!host) return null;

  // The Nexus API authenticates by session cookie; a baked key is optional.
  return {
    id: SEEDED_DEFAULT_BACKEND_ID,
    name: DEFAULT_LOCAL_BACKEND_NAME,
    host,
    apiKey: getAgentServerSessionApiKey() ?? "",
    kind: "local",
  };
}
