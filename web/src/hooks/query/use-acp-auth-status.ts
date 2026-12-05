import { useModelStatus } from "#/hooks/query/use-model-status";

export type AcpAuthStatus = "authenticated" | "unauthenticated" | "unknown";

interface UseAcpAuthStatusOptions {
  /** Skip the lookup until the consuming surface is visible. Defaults to true. */
  enabled?: boolean;
}

/**
 * Whether the account can start a session with this adapter: with its own key,
 * or with the platform's default. Read from the API's model status, so nothing
 * runs on a host. An adapter the API does not know is "unknown".
 */
export function useAcpAuthStatus(
  providerKey: string | null | undefined,
  options: UseAcpAuthStatusOptions = {},
) {
  const { enabled = true } = options;
  const query = useModelStatus();
  const active = enabled && !!providerKey;
  const entry = active
    ? query.data?.find((item) => item.agent_kind === providerKey)
    : undefined;

  let status: AcpAuthStatus = "unknown";
  if (entry) {
    status = entry.source === "none" ? "unauthenticated" : "authenticated";
  }

  return { status, isChecking: active && query.isLoading };
}
