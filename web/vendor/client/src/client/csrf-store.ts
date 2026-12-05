/**
 * The CSRF token of the signed-in session.
 *
 * The API answers a login with it and wants it back in `X-CSRF-Token` on every request that is not
 * a read. It lives in memory only: after a reload the page asks `POST /api/v1/auth/csrf/refresh`,
 * which returns the token the session cookie belongs to.
 */

let csrfToken: string | null = null;

const SAFE_METHODS = new Set(["GET", "HEAD", "OPTIONS"]);

export const CSRF_HEADER = "X-CSRF-Token";

export function setCsrfToken(token: string | null | undefined): void {
  csrfToken = token || null;
}

export function getCsrfToken(): string | null {
  return csrfToken;
}

export function clearCsrfToken(): void {
  csrfToken = null;
}

/** The header a request of this method must carry, or an empty object when it needs none. */
export function csrfHeaderFor(method: string): Record<string, string> {
  if (!csrfToken || SAFE_METHODS.has(method.toUpperCase())) {
    return {};
  }
  return { [CSRF_HEADER]: csrfToken };
}
