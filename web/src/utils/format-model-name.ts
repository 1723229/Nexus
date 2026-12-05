export function formatModelNameForDisplay(
  model: string | null | undefined,
): string | null {
  return model || null;
}

/**
 * Format a routing model string for display, stripping the provider route
 * prefix (e.g. `anthropic/[REDACTED]` becomes `[REDACTED]`) so a
 * conversation chip shows a meaningful model name rather than the full path.
 *
 * Returns `null` for an empty or nullish input, and falls back to the original
 * string when stripping the prefix would leave nothing (e.g. a trailing slash).
 */
export function formatNativeModelName(
  model: string | null | undefined,
): string | null {
  if (!model) return null;
  return model.split("/").pop() || model;
}

/** Display label used by the LLM-profile picker sub-line. */
export function formatModelPillLabel(
  model: string | null | undefined,
): string | null {
  return model || null;
}
