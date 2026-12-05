import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import ProjectRegistryService, {
  type ProjectInput,
  type ProjectPatch,
  type ProjectRole,
} from "#/api/project-registry/project-registry.api";

export const PROJECT_REGISTRY_QUERY_KEY = ["project-registry"] as const;

export function useRegistryProjects() {
  return useQuery({
    queryKey: [...PROJECT_REGISTRY_QUERY_KEY, "list"],
    queryFn: () => ProjectRegistryService.list(),
  });
}

export function useRegistryProject(id: number | null) {
  return useQuery({
    queryKey: [...PROJECT_REGISTRY_QUERY_KEY, "one", id],
    queryFn: () => ProjectRegistryService.get(id as number),
    enabled: id !== null,
    retry: false,
  });
}

export function useProjectMembers(id: number, enabled: boolean) {
  return useQuery({
    queryKey: [...PROJECT_REGISTRY_QUERY_KEY, "members", id],
    queryFn: () => ProjectRegistryService.members(id),
    enabled,
  });
}

/** Only a maintainer may read these. */
export function useProjectRequests(id: number, enabled: boolean) {
  return useQuery({
    queryKey: [...PROJECT_REGISTRY_QUERY_KEY, "requests", id],
    queryFn: () => ProjectRegistryService.requests(id),
    enabled,
  });
}

export function useProjectMemory(id: number, enabled: boolean) {
  return useQuery({
    queryKey: [...PROJECT_REGISTRY_QUERY_KEY, "memory", id],
    queryFn: () => ProjectRegistryService.memory(id),
    enabled,
  });
}

export function useProjectMemoryFile(id: number, name: string | null) {
  return useQuery({
    queryKey: [...PROJECT_REGISTRY_QUERY_KEY, "memory-file", id, name],
    queryFn: () => ProjectRegistryService.memoryFile(id, name as string),
    enabled: name !== null,
  });
}

export function useProjectMutations() {
  const queryClient = useQueryClient();
  const refresh = () =>
    queryClient.invalidateQueries({ queryKey: PROJECT_REGISTRY_QUERY_KEY });

  const create = useMutation({
    mutationFn: (input: ProjectInput) => ProjectRegistryService.create(input),
    onSuccess: refresh,
  });
  const update = useMutation({
    mutationFn: (args: { id: number; patch: ProjectPatch }) =>
      ProjectRegistryService.update(args.id, args.patch),
    onSuccess: refresh,
  });
  const remove = useMutation({
    mutationFn: (id: number) => ProjectRegistryService.remove(id),
    onSuccess: refresh,
  });
  // The page reports these two errors itself, so the global handler must not toast them again.
  const addMember = useMutation({
    mutationFn: (args: { id: number; username: string; role: ProjectRole }) =>
      ProjectRegistryService.addMember(args.id, args.username, args.role),
    onSuccess: refresh,
    meta: { disableToast: true },
  });
  const setRole = useMutation({
    mutationFn: (args: { id: number; userId: number; role: ProjectRole }) =>
      ProjectRegistryService.setRole(args.id, args.userId, args.role),
    onSuccess: refresh,
    meta: { disableToast: true },
  });
  const removeMember = useMutation({
    mutationFn: (args: { id: number; userId: number }) =>
      ProjectRegistryService.removeMember(args.id, args.userId),
    onSuccess: refresh,
  });
  const askToJoin = useMutation({
    mutationFn: (args: { id: number; message: string }) =>
      ProjectRegistryService.askToJoin(args.id, args.message),
    onSuccess: refresh,
  });
  const decide = useMutation({
    mutationFn: (args: {
      id: number;
      requestId: number;
      status: "approved" | "rejected";
    }) => ProjectRegistryService.decide(args.id, args.requestId, args.status),
    onSuccess: refresh,
  });

  return {
    create,
    update,
    remove,
    addMember,
    setRole,
    removeMember,
    askToJoin,
    decide,
  };
}
