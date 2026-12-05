import i18n from "#/i18n";

/** Translations of the API's error codes live under this prefix in `translation.json`. */
const KEY_PREFIX = "API_ERROR$";

/** The stable `code` the API sends beside an error's English `detail`, if the body has one. */
export function apiErrorCode(body: unknown): string | null {
  if (!body || typeof body !== "object") return null;
  const { code } = body as { code?: unknown };
  return typeof code === "string" && /^[a-z0-9_]+$/.test(code) ? code : null;
}

/**
 * The error in the reader's language, or `null` when the API sent no code or nobody has translated it.
 *
 * The English `detail` is the fallback the caller keeps, so a new error that has no translation yet is shown in
 * English rather than as a key.
 */
export function translatedApiError(body: unknown): string | null {
  const code = apiErrorCode(body);
  if (!code) return null;

  const key = `${KEY_PREFIX}${code.toUpperCase()}`;
  return i18n.exists(key) ? i18n.t(key) : null;
}
