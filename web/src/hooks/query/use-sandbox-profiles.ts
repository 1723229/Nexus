import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import SandboxProfileService, {
  type SandboxProfile,
  type SandboxProfileInput,
  type SandboxProfilePatch,
  type SandboxProfileSummary,
} from "#/api/sandbox-profile-service/sandbox-profile-service.api";

export const SANDBOX_PROFILES_QUERY_KEY = ["sandbox-profiles"] as const;

/** The profiles the account can see; polled while one is building so the status moves on its own. */
export function useSandboxProfiles() {
  return useQuery({
    queryKey: SANDBOX_PROFILES_QUERY_KEY,
    queryFn: () => SandboxProfileService.list(),
    refetchInterval: (query) =>
      (query.state.data as SandboxProfileSummary[] | undefined)?.some(
        (profile) => profile.build_status === "building",
      )
        ? 3_000
        : 60_000,
  });
}

export function useSandboxProfileMutations() {
  const queryClient = useQueryClient();
  const refresh = () =>
    queryClient.invalidateQueries({ queryKey: SANDBOX_PROFILES_QUERY_KEY });

  const create = useMutation({
    mutationFn: (input: SandboxProfileInput) =>
      SandboxProfileService.create(input),
    onSuccess: refresh,
  });
  const update = useMutation({
    mutationFn: (args: { id: number; patch: SandboxProfilePatch }) =>
      SandboxProfileService.update(args.id, args.patch),
    onSuccess: refresh,
  });
  const remove = useMutation({
    mutationFn: (id: number) => SandboxProfileService.remove(id),
    onSuccess: refresh,
  });
  const build = useMutation({
    mutationFn: (id: number) => SandboxProfileService.build(id),
    onSuccess: refresh,
  });

  return { create, update, remove, build };
}

export function isFullProfile(
  profile: SandboxProfile | SandboxProfileSummary,
): profile is SandboxProfile {
  return "dockerfile" in profile;
}
