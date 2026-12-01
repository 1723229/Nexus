import { useQuery } from '@tanstack/react-query';
import { QueryKeys, dataService } from 'librechat-data-provider';

/** Response type for active jobs query */
export interface ActiveJobsResponse {
  activeJobIds: string[];
}

/**
 * React Query hook for active job IDs.
 * - Polls while jobs are active
 * - Shows generation indicators in conversation list
 */
export const ACTIVE_JOBS_POLL_MS = 5_000;

/**
 * How long to keep asking after the last job this client knew about ended.
 *
 * A run that the server starts for itself (a schedule firing, say) begins as
 * part of finishing the one before it. Finishing a run also empties this
 * list, so stopping the poll on an empty list would go quiet at exactly the
 * moment a successor appears, and with the tab already focused there is no
 * focus refetch to recover.
 */
export const ACTIVE_JOBS_SUCCESSOR_GRACE_MS = 30_000;

/** Module-scoped rather than per-observer: this is one shared query, and a
 *  component mounting mid-handover should inherit the grace, not restart it. */
let lastListedActiveJobsAt = 0;

/** @internal Test seam — the grace window is wall-clock state. */
export function resetActiveJobsGrace(): void {
  lastListedActiveJobsAt = 0;
}

/**
 * A run was just admitted by some other means (a schedule's run-now) without the list ever
 * reporting it. Restart the handover window from this observation so the poll notices it.
 */
export function extendActiveJobsGrace(): void {
  lastListedActiveJobsAt = Date.now();
}

export function getActiveJobsRefetchInterval(data?: ActiveJobsResponse): number | false {
  if ((data?.activeJobIds?.length ?? 0) > 0) {
    lastListedActiveJobsAt = Date.now();
    return ACTIVE_JOBS_POLL_MS;
  }
  return Date.now() - lastListedActiveJobsAt < ACTIVE_JOBS_SUCCESSOR_GRACE_MS
    ? ACTIVE_JOBS_POLL_MS
    : false;
}

export function useActiveJobs(enabled = true) {
  return useQuery({
    queryKey: [QueryKeys.activeJobs],
    queryFn: () => dataService.getActiveJobs(),
    enabled,
    staleTime: 5_000,
    refetchOnMount: true,
    /** Unconditional: the interval is off while nothing is listed, so a run
     *  another client started during the last `staleTime` window would be
     *  invisible until some unrelated refetch, and returning to the tab is
     *  exactly when a pane needs to know whether its history has moved. */
    refetchOnWindowFocus: 'always',
    refetchInterval: (data?: ActiveJobsResponse) => getActiveJobsRefetchInterval(data),
    retry: false,
  });
}
