/**
 * Ties the session socket to the page's visibility. Ported from OpenHands (MIT), src/hooks/use-page-visibility-reconnect.ts.
 *
 * A mobile background and foreground cycle then makes one clean disconnect and one immediate reconnect, instead of the OS
 * killing the socket silently and a backoff timer, frozen with everything else while hidden, firing a burst of stale retries
 * once it thaws.
 */
import { useEffect, useRef } from 'react';

/** How long a hidden tab keeps its socket: a quick app switch or alt-tab never touches the connection. */
const HIDE_DEBOUNCE_MS = 3000;

export function isMobileUserAgent(): boolean {
  return typeof navigator !== 'undefined' && /Android|iPhone|iPad|iPod|Mobile/i.test(navigator.userAgent);
}

export interface UsePageVisibilityReconnectOptions {
  /** Wire no listeners while there is nothing to manage. */
  enabled: boolean;
  /** Close the socket cleanly. The hidden path calls it on mobile only; the freeze path calls it everywhere. */
  disconnect: () => void;
  /** Check the connection and reconnect what is not open, on every return to the foreground, bypassing the backoff. */
  reconnectIfStale: () => void;
}

export function usePageVisibilityReconnect({
  enabled,
  disconnect,
  reconnectIfStale,
}: UsePageVisibilityReconnectOptions): void {
  // Refs, so the effect does not depend on callbacks that are made again on most renders.
  const disconnectRef = useRef(disconnect);
  disconnectRef.current = disconnect;
  const reconnectRef = useRef(reconnectIfStale);
  reconnectRef.current = reconnectIfStale;

  useEffect(() => {
    if (!enabled) {
      return undefined;
    }
    let hideTimeout: ReturnType<typeof setTimeout> | null = null;
    const clearHideTimeout = () => {
      if (hideTimeout !== null) {
        clearTimeout(hideTimeout);
        hideTimeout = null;
      }
    };

    const handleHidden = () => {
      if (!isMobileUserAgent()) {
        return;
      }
      // Restart rather than stack: rapid flapping pushes the teardown out instead of queueing a second one.
      clearHideTimeout();
      hideTimeout = setTimeout(() => {
        hideTimeout = null;
        disconnectRef.current();
      }, HIDE_DEBOUNCE_MS);
    };

    const handleVisible = () => {
      // A return inside the grace period cancels the pending teardown before it runs.
      clearHideTimeout();
      reconnectRef.current();
    };

    const handleVisibilityChange = () => {
      if (document.visibilityState === 'hidden') {
        handleHidden();
      } else {
        handleVisible();
      }
    };

    // freeze fires right before the browser suspends the page, so there is no time left to debounce, on any platform.
    const handleFreeze = () => {
      clearHideTimeout();
      disconnectRef.current();
    };

    document.addEventListener('visibilitychange', handleVisibilityChange);
    window.addEventListener('pagehide', handleHidden);
    window.addEventListener('pageshow', handleVisible);
    document.addEventListener('freeze', handleFreeze);
    document.addEventListener('resume', handleVisible);
    return () => {
      clearHideTimeout();
      document.removeEventListener('visibilitychange', handleVisibilityChange);
      window.removeEventListener('pagehide', handleHidden);
      window.removeEventListener('pageshow', handleVisible);
      document.removeEventListener('freeze', handleFreeze);
      document.removeEventListener('resume', handleVisible);
    };
  }, [enabled]);
}
