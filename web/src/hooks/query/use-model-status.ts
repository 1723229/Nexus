import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import ModelService, {
  ADAPTER_SECRETS,
  type ModelAdapter,
} from "#/api/model-service/model-service.api";

export const MODEL_STATUS_QUERY_KEY = ["model-status"] as const;

/** For each adapter: your own key, the platform's default, or nothing. */
export function useModelStatus() {
  return useQuery({
    queryKey: MODEL_STATUS_QUERY_KEY,
    queryFn: () => ModelService.status(),
  });
}

export interface SaveModelInput {
  agent: ModelAdapter;
  /** A new key; empty keeps the stored one. */
  apiKey: string;
  /** The endpoint; `null` leaves it, an empty text removes it. */
  baseUrl: string | null;
  /** The model; `null` leaves it, an empty text clears it. */
  model: string | null;
}

export function useModelMutations() {
  const queryClient = useQueryClient();
  const refresh = () =>
    queryClient.invalidateQueries({ queryKey: MODEL_STATUS_QUERY_KEY });

  const save = useMutation({
    mutationFn: async (input: SaveModelInput) => {
      const names = ADAPTER_SECRETS[input.agent];
      if (input.apiKey.trim())
        await ModelService.saveSecret(names.key, input.apiKey.trim());
      if (input.baseUrl !== null) {
        if (input.baseUrl.trim())
          await ModelService.saveSecret(names.baseUrl, input.baseUrl.trim());
        else await ModelService.deleteSecret(names.baseUrl);
      }
      if (input.model !== null)
        await ModelService.saveModel(input.agent, input.model.trim());
    },
    onSuccess: refresh,
  });

  const removeKey = useMutation({
    mutationFn: async (agent: ModelAdapter) => {
      const names = ADAPTER_SECRETS[agent];
      await ModelService.deleteSecret(names.key);
      await ModelService.deleteSecret(names.baseUrl);
    },
    onSuccess: refresh,
  });

  return { save, removeKey };
}
