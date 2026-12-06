import { useQuery } from "@tanstack/react-query";
import { modelApi } from "#/api/model-routing";

export const MODEL_STATUS_QUERY_KEY = ["model-routing", "effective"] as const;
export function useModelStatus(enabled = true) {
  return useQuery({
    queryKey: MODEL_STATUS_QUERY_KEY,
    queryFn: modelApi.effective,
    enabled,
  });
}
