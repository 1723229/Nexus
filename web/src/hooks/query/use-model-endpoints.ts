import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import ModelEndpointService, {
  type ModelEndpointInput,
  type ModelEndpointPatch,
} from "#/api/model-endpoint-service/model-endpoint-service.api";
import { MODEL_STATUS_QUERY_KEY } from "#/hooks/query/use-model-status";

export const MODEL_ENDPOINTS_QUERY_KEY = ["model-endpoints"] as const;

export function useModelEndpoints() {
  return useQuery({
    queryKey: MODEL_ENDPOINTS_QUERY_KEY,
    queryFn: () => ModelEndpointService.list(),
  });
}

export function useModelEndpointMutations() {
  const queryClient = useQueryClient();
  const refresh = () => {
    queryClient.invalidateQueries({ queryKey: MODEL_ENDPOINTS_QUERY_KEY });
    queryClient.invalidateQueries({ queryKey: MODEL_STATUS_QUERY_KEY });
  };

  const create = useMutation({
    mutationFn: (input: ModelEndpointInput) =>
      ModelEndpointService.create(input),
    onSuccess: refresh,
  });
  const update = useMutation({
    mutationFn: (args: { id: number; patch: ModelEndpointPatch }) =>
      ModelEndpointService.update(args.id, args.patch),
    onSuccess: refresh,
  });
  const remove = useMutation({
    mutationFn: (id: number) => ModelEndpointService.remove(id),
    onSuccess: refresh,
  });

  return { create, update, remove };
}
