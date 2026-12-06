/**
 * Shared layout tokens for /settings/* and extensions pages (/skills, /mcp,
 * /plugins) so mobile gets horizontal inset while desktop keeps the aside +
 * `gap-10` + right gutter pattern.
 *
 * `scrollbar-gutter: stable` keeps the gutter reserved when the page stops
 * overflowing. Without it, filtering a list short enough to fit drops the
 * scrollbar and the centered content jumps sideways into the freed space.
 */
export const settingsLikeMainScrollClassName =
  "flex min-h-0 min-w-0 flex-1 flex-col overflow-x-hidden overflow-y-auto [scrollbar-gutter:stable] custom-scrollbar-always px-4 pt-8 pb-12 lg:px-0 lg:pr-3.5";

/** Same scroll shell as {@link settingsLikeMainScrollClassName} but desktop top padding comes from the outer `lg:pt-8` wrapper ({@link SettingsLayout}). */
export const settingsLayoutMainScrollClassName =
  "flex h-full min-h-0 min-w-0 flex-1 flex-col overflow-x-hidden overflow-y-auto [scrollbar-gutter:stable] custom-scrollbar-always px-5 pt-4 pb-12 lg:pl-0 lg:pt-0 lg:pr-8";

export const workspacePageClassName =
  "mx-auto flex min-w-0 w-full max-w-280 flex-col gap-7 px-5 py-6 sm:px-8 lg:px-12 lg:py-10";

export const workspacePageTitleClassName =
  "text-3xl font-bold leading-tight tracking-tight text-foreground lg:text-4xl";
