import {
  useInfiniteQuery,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import ProjectRegistryService, {
  type ProjectInput,
  type ProjectPatch,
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

export function useProjectCandidates(id: number, search: string) {
  return useInfiniteQuery({
    queryKey: [...PROJECT_REGISTRY_QUERY_KEY, "candidates", id, search],
    queryFn: ({ pageParam }) =>
      ProjectRegistryService.candidates(id, pageParam, search),
    initialPageParam: 1,
    getNextPageParam: (last, _pages, page) =>
      last.has_more ? page + 1 : undefined,
    meta: { disableToast: true },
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
  const replaceMembers = useMutation({
    mutationFn: (args: {
      id: number;
      userIds: number[];
      expectedUserIds: number[];
    }) =>
      ProjectRegistryService.replaceMembers(
        args.id,
        args.userIds,
        args.expectedUserIds,
      ),
    onSuccess: (members, { id }) => {
      queryClient.setQueryData(
        [...PROJECT_REGISTRY_QUERY_KEY, "members", id],
        members,
      );
      void refresh();
    },
    meta: { disableToast: true },
  });

  return { create, update, remove, replaceMembers };
}
