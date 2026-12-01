jest.mock('librechat-data-provider', () => ({
  QueryKeys: { activeJobs: 'activeJobs' },
  dataService: { getActiveJobs: jest.fn() },
}));

jest.mock('@tanstack/react-query', () => ({
  useQuery: jest.fn(() => ({ data: undefined })),
}));

import { useQuery } from '@tanstack/react-query';
import {
  useActiveJobs,
  resetActiveJobsGrace,
  extendActiveJobsGrace,
  getActiveJobsRefetchInterval,
  ACTIVE_JOBS_POLL_MS,
  ACTIVE_JOBS_SUCCESSOR_GRACE_MS,
} from '../activeJobs';

describe('useActiveJobs focus behaviour', () => {
  it('refetches on focus unconditionally rather than only when stale', () => {
    (useQuery as jest.Mock).mockClear();

    useActiveJobs();

    const options = (useQuery as jest.Mock).mock.calls[0][0];
    /**
     * A run another client starts inside the `staleTime` window is invisible to
     * a plain `true`, which only refetches stale queries — and the interval is
     * off while nothing is listed, so nothing else would come back for it.
     * Returning to a tab is exactly when a pane needs to know its history moved.
     */
    expect(options.refetchOnWindowFocus).toBe('always');
    expect(options.staleTime).toBe(5_000);
  });

  it('polls while something is listed', () => {
    (useQuery as jest.Mock).mockClear();
    resetActiveJobsGrace();

    useActiveJobs();

    const options = (useQuery as jest.Mock).mock.calls[0][0];
    expect(options.refetchInterval({ activeJobIds: ['convo-1'] })).toBe(ACTIVE_JOBS_POLL_MS);
  });
});

describe('useActiveJobs successor grace', () => {
  let now = 1_000_000;

  beforeEach(() => {
    now = 1_000_000;
    jest.spyOn(Date, 'now').mockImplementation(() => now);
    resetActiveJobsGrace();
  });

  afterEach(() => {
    (Date.now as jest.Mock).mockRestore?.();
    resetActiveJobsGrace();
  });

  it('does not poll for an empty list it has never seen fill', () => {
    expect(getActiveJobsRefetchInterval({ activeJobIds: [] })).toBe(false);
  });

  it('keeps asking across the handover to a server-started successor', () => {
    /**
     * The run ends, the client removes its own job, and the backend starts the
     * next one it owns. Going quiet on the empty list is what leaves the pane on
     * the previous turn until a reload.
     */
    expect(getActiveJobsRefetchInterval({ activeJobIds: ['convo-1'] })).toBe(ACTIVE_JOBS_POLL_MS);

    now += 1_000;
    expect(getActiveJobsRefetchInterval({ activeJobIds: [] })).toBe(ACTIVE_JOBS_POLL_MS);
  });

  it('restarts the window from an admission the list never saw', () => {
    now += ACTIVE_JOBS_SUCCESSOR_GRACE_MS * 3;
    expect(getActiveJobsRefetchInterval({ activeJobIds: [] })).toBe(false);

    extendActiveJobsGrace();
    expect(getActiveJobsRefetchInterval({ activeJobIds: [] })).toBe(ACTIVE_JOBS_POLL_MS);

    now += ACTIVE_JOBS_SUCCESSOR_GRACE_MS + 1;
    expect(getActiveJobsRefetchInterval({ activeJobIds: [] })).toBe(false);
  });

  it('stops once the handover window has passed without a successor', () => {
    expect(getActiveJobsRefetchInterval({ activeJobIds: ['convo-1'] })).toBe(ACTIVE_JOBS_POLL_MS);

    now += ACTIVE_JOBS_SUCCESSOR_GRACE_MS + 1;
    expect(getActiveJobsRefetchInterval({ activeJobIds: [] })).toBe(false);
  });

  it('renews the window when the successor turns up', () => {
    getActiveJobsRefetchInterval({ activeJobIds: ['convo-1'] });
    now += 1_000;
    getActiveJobsRefetchInterval({ activeJobIds: [] });

    now += 1_000;
    expect(getActiveJobsRefetchInterval({ activeJobIds: ['convo-1'] })).toBe(ACTIVE_JOBS_POLL_MS);

    now += ACTIVE_JOBS_SUCCESSOR_GRACE_MS - 1;
    expect(getActiveJobsRefetchInterval({ activeJobIds: [] })).toBe(ACTIVE_JOBS_POLL_MS);
  });
});
