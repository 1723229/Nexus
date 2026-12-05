import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import ScheduleService, {
  type ScheduleInput,
  type SchedulePatch,
} from "#/api/schedule-service/schedule-service.api";

export const SCHEDULES_QUERY_KEY = ["schedules"] as const;

/** The signed-in account's scheduled tasks, polled so a run's progress shows without a reload. */
export function useSchedules() {
  return useQuery({
    queryKey: SCHEDULES_QUERY_KEY,
    queryFn: () => ScheduleService.list(),
    refetchInterval: 30_000,
  });
}

export function useScheduleRuns(id: number | null) {
  return useQuery({
    queryKey: [...SCHEDULES_QUERY_KEY, "runs", id],
    queryFn: () => ScheduleService.runs(id as number),
    enabled: id !== null,
    refetchInterval: 15_000,
  });
}

export function useScheduleMutations() {
  const queryClient = useQueryClient();
  const refresh = () =>
    queryClient.invalidateQueries({ queryKey: SCHEDULES_QUERY_KEY });

  const create = useMutation({
    mutationFn: (input: ScheduleInput) => ScheduleService.create(input),
    onSuccess: refresh,
  });
  const update = useMutation({
    mutationFn: (args: { id: number; patch: SchedulePatch }) =>
      ScheduleService.update(args.id, args.patch),
    onSuccess: refresh,
  });
  const remove = useMutation({
    mutationFn: (id: number) => ScheduleService.remove(id),
    onSuccess: refresh,
  });
  const runNow = useMutation({
    mutationFn: (id: number) => ScheduleService.runNow(id),
    onSuccess: refresh,
  });

  return { create, update, remove, runNow };
}
