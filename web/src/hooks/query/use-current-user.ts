import { useQuery } from "@tanstack/react-query";
import { HttpError } from "@nexus/client";
import AuthService from "#/api/auth-service/auth-service.api";

export const CURRENT_USER_QUERY_KEY = ["current-user"] as const;

/**
 * The signed-in account: `null` once the API says nobody is signed in. A network failure is an
 * error rather than `null`, so an outage does not bounce a signed-in person to the login page.
 */
export function useCurrentUser() {
  return useQuery({
    queryKey: CURRENT_USER_QUERY_KEY,
    queryFn: () => AuthService.currentUser(),
    retry: (count, error) =>
      !(error instanceof HttpError && error.status === 401) && count < 1,
    staleTime: 1000 * 60 * 5,
    refetchOnWindowFocus: "always",
    meta: { disableToast: true },
  });
}
