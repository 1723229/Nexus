import { useModelStatus } from "#/hooks/query/use-model-status";

interface LlmConfiguredResult {
  /** True when at least one agent has a model key, the account's own or the platform's default. */
  isConfigured: boolean;
  /** True until the answer is known; callers show nothing then, so a warning never flashes. */
  isLoading: boolean;
}

/** Whether a conversation could start: some agent has a key to run with. */
export function useLlmConfigured(): LlmConfiguredResult {
  const { data, isLoading, isError } = useModelStatus();
  return {
    isConfigured: (data ?? []).some((adapter) => adapter.source !== "none"),
    isLoading: isLoading || (isError && !data),
  };
}
