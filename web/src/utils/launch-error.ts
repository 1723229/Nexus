import { isHttpError } from "@nexus/client";
import { translatedApiError } from "#/utils/api-error-code";

/**
 * The sentence a person should read when starting a conversation fails.
 * The API explains itself ("You have reached the limit of running
 * conversations..."), so prefer its text over "HTTP 429: Too Many Requests".
 */
export function launchErrorMessage(error: unknown, fallback: string): string {
  if (isHttpError(error)) {
    return translatedApiError(error.response) ?? error.detail ?? fallback;
  }
  return error instanceof Error && error.message ? error.message : fallback;
}

/** Whether going back and sending again later can succeed without any change. */
export function isRetryableLaunchError(error: unknown): boolean {
  return isHttpError(error) && [408, 429, 502, 503, 504].includes(error.status);
}
