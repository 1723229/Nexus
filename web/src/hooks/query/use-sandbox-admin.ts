import {
  useInfiniteQuery,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import SandboxAdminService, {
  type PlatformQuota,
  type UserQuota,
} from "#/api/sandbox-admin-service/sandbox-admin-service.api";

const QUOTA_KEY = ["sandbox-admin", "quota"] as const;
const INSTANCES_KEY = ["sandbox-admin", "instances"] as const;
const CAPACITY_KEY = ["sandbox-admin", "capacity"] as const;
const EVENTS_KEY = ["sandbox-admin", "events"] as const;

export function useSandboxQuota() {
  return useQuery({
    queryKey: QUOTA_KEY,
    queryFn: () => SandboxAdminService.quota(),
  });
}

/** Every change is logged, so the log is read again with the limits. */
export function useSandboxQuotaMutations() {
  const queryClient = useQueryClient();
  const refresh = () =>
    Promise.all([
      queryClient.invalidateQueries({ queryKey: QUOTA_KEY }),
      queryClient.invalidateQueries({ queryKey: CAPACITY_KEY }),
      queryClient.invalidateQueries({ queryKey: EVENTS_KEY }),
    ]);

  const setPlatform = useMutation({
    mutationFn: (quota: PlatformQuota) =>
      SandboxAdminService.setPlatform(quota),
    onSuccess: refresh,
  });
  const setUser = useMutation({
    mutationFn: (args: { userId: number; quota: UserQuota }) =>
      SandboxAdminService.setUser(args.userId, args.quota),
    onSuccess: refresh,
  });
  const removeUser = useMutation({
    mutationFn: (userId: number) => SandboxAdminService.removeUser(userId),
    onSuccess: refresh,
  });

  return { setPlatform, setUser, removeUser };
}

/** Polled, since a sandbox can start or be reclaimed while the page is open. */
export function useSandboxInstances() {
  return useQuery({
    queryKey: INSTANCES_KEY,
    queryFn: () => SandboxAdminService.instances(),
    refetchInterval: 10_000,
  });
}

export function useSandboxCapacity() {
  return useQuery({
    queryKey: CAPACITY_KEY,
    queryFn: () => SandboxAdminService.capacity(),
    refetchInterval: 10_000,
  });
}

export function useStopSandbox() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: (conversationId: string) =>
      SandboxAdminService.stop(conversationId),
    onSuccess: () =>
      Promise.all([
        queryClient.invalidateQueries({ queryKey: INSTANCES_KEY }),
        queryClient.invalidateQueries({ queryKey: CAPACITY_KEY }),
        queryClient.invalidateQueries({ queryKey: EVENTS_KEY }),
      ]),
  });
}

export function useSandboxEvents(kind: string | undefined) {
  return useInfiniteQuery({
    queryKey: [...EVENTS_KEY, kind ?? "all"],
    initialPageParam: undefined as number | undefined,
    queryFn: ({ pageParam }) =>
      SandboxAdminService.events({ before: pageParam, kind }),
    getNextPageParam: (page) => page.next_page_id ?? undefined,
  });
}
