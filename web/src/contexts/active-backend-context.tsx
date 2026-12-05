import React from "react";
import {
  getSnapshot,
  NO_BACKEND,
  subscribeActiveBackend,
} from "#/api/backend-registry/active-store";
import { makeDefaultLocalBackend } from "#/api/backend-registry/default-backend";
import {
  type Backend,
  type ResolvedActiveBackend,
} from "#/api/backend-registry/types";

interface ActiveBackendContextValue {
  backends: Backend[];
  active: ResolvedActiveBackend;
}

const ActiveBackendContext =
  React.createContext<ActiveBackendContextValue | null>(null);

/** Serves the API this page was loaded from; the registry only holds that one backend. */
export function ActiveBackendProvider({
  children,
}: {
  children: React.ReactNode;
}) {
  const snapshot = React.useSyncExternalStore(
    subscribeActiveBackend,
    getSnapshot,
    getSnapshot,
  );

  const value = React.useMemo<ActiveBackendContextValue>(
    () => ({ backends: snapshot.backends, active: snapshot.active }),
    [snapshot],
  );

  return (
    <ActiveBackendContext.Provider value={value}>
      {children}
    </ActiveBackendContext.Provider>
  );
}

export function useActiveBackendContext(): ActiveBackendContextValue {
  const ctx = React.useContext(ActiveBackendContext);
  if (!ctx) {
    throw new Error(
      "useActiveBackendContext must be used inside <ActiveBackendProvider>",
    );
  }
  return ctx;
}

/**
 * The resolved backend. Outside an `<ActiveBackendProvider>` (a unit test mounting a narrow
 * component) it is the backend derived from the page's own origin.
 */
export function useActiveBackend(): ResolvedActiveBackend {
  const ctx = React.useContext(ActiveBackendContext);
  if (ctx) return ctx.active;
  return { backend: makeDefaultLocalBackend() ?? NO_BACKEND };
}
