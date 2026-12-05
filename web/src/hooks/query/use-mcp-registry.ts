import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import McpRegistryService, {
  type McpServerInput,
  type McpServerPatch,
} from "#/api/mcp-registry/mcp-registry.api";

export const MCP_REGISTRY_QUERY_KEY = ["mcp-registry"] as const;

/** The MCP servers the signed-in account can see, with where each is in force. */
export function useMcpServers() {
  return useQuery({
    queryKey: MCP_REGISTRY_QUERY_KEY,
    queryFn: () => McpRegistryService.list(),
  });
}

export function useMcpRegistryMutations() {
  const queryClient = useQueryClient();
  const refresh = () =>
    queryClient.invalidateQueries({ queryKey: MCP_REGISTRY_QUERY_KEY });

  const create = useMutation({
    mutationFn: (input: McpServerInput) => McpRegistryService.create(input),
    onSuccess: refresh,
  });
  const update = useMutation({
    mutationFn: (args: { id: number; patch: McpServerPatch }) =>
      McpRegistryService.update(args.id, args.patch),
    onSuccess: refresh,
  });
  const remove = useMutation({
    mutationFn: (id: number) => McpRegistryService.remove(id),
    onSuccess: refresh,
  });
  const setEnabled = useMutation({
    mutationFn: (args: { bindingId: number; enabled: boolean }) =>
      McpRegistryService.setEnabled(args.bindingId, args.enabled),
    onSuccess: refresh,
  });
  const test = useMutation({
    mutationFn: (id: number) => McpRegistryService.test(id),
  });

  return { create, update, remove, setEnabled, test };
}
