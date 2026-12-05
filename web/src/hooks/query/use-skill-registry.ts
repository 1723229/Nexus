import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import SkillRegistryService, {
  type DraftPatch,
  type SkillCreateInput,
} from "#/api/skill-registry/skill-registry.api";

export const SKILL_REGISTRY_QUERY_KEY = ["skill-registry"] as const;

/** The skills the signed-in account can see. */
export function useRegistrySkills() {
  return useQuery({
    queryKey: SKILL_REGISTRY_QUERY_KEY,
    queryFn: () => SkillRegistryService.list(),
  });
}

/** The versions of one skill; only somebody who may change it sees its draft. */
export function useSkillVersions(skillId: number | null) {
  return useQuery({
    queryKey: [...SKILL_REGISTRY_QUERY_KEY, "versions", skillId],
    queryFn: () => SkillRegistryService.versions(skillId as number),
    enabled: skillId !== null,
  });
}

/** One version with its text, for the editor and the version viewer. */
export function useSkillVersion(skillId: number, version: number | null) {
  return useQuery({
    queryKey: [...SKILL_REGISTRY_QUERY_KEY, "version", skillId, version],
    queryFn: () => SkillRegistryService.version(skillId, version as number),
    enabled: version !== null,
  });
}

export function useSkillRegistryMutations() {
  const queryClient = useQueryClient();
  const refresh = () =>
    queryClient.invalidateQueries({ queryKey: SKILL_REGISTRY_QUERY_KEY });

  const create = useMutation({
    mutationFn: (input: SkillCreateInput) => SkillRegistryService.create(input),
    onSuccess: refresh,
  });
  const publish = useMutation({
    mutationFn: (id: number) => SkillRegistryService.publish(id),
    onSuccess: refresh,
  });
  const startDraft = useMutation({
    mutationFn: (id: number) => SkillRegistryService.startDraft(id),
    onSuccess: refresh,
  });
  const editDraft = useMutation({
    mutationFn: (args: { id: number; patch: DraftPatch }) =>
      SkillRegistryService.editDraft(args.id, args.patch),
    onSuccess: refresh,
  });
  const rollback = useMutation({
    mutationFn: (args: { id: number; version: number }) =>
      SkillRegistryService.rollback(args.id, args.version),
    onSuccess: refresh,
  });
  const rename = useMutation({
    mutationFn: (args: { id: number; name: string }) =>
      SkillRegistryService.rename(args.id, args.name),
    onSuccess: refresh,
  });
  const remove = useMutation({
    mutationFn: (id: number) => SkillRegistryService.remove(id),
    onSuccess: refresh,
  });
  const setEnabled = useMutation({
    mutationFn: (args: { bindingId: number; enabled: boolean }) =>
      SkillRegistryService.setEnabled(args.bindingId, args.enabled),
    onSuccess: refresh,
  });

  return {
    create,
    publish,
    startDraft,
    editDraft,
    rollback,
    rename,
    remove,
    setEnabled,
  };
}
