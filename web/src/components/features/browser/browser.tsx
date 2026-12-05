import { BrowserSnapshot } from "./browser-snapshot";
import { BrowserChromeBar } from "./browser-chrome-bar";
import { EmptyBrowserMessage } from "./empty-browser-message";
import { useBrowserStore } from "#/stores/browser-store";
import { useMemo } from "react";
import { useEventStore } from "#/stores/use-event-store";
import { getBrowserCapture } from "#/utils/browser-capture";

export function BrowserPanel() {
  const native = useBrowserStore();
  const events = useEventStore((state) => state.events);
  const recorded = useMemo(() => getBrowserCapture(events), [events]);
  const { url, screenshotSrc } = recorded ?? native;
  const hasPage = Boolean(screenshotSrc);

  const imgSrc = /^data:image\/(png|jpeg|webp);base64,/.test(screenshotSrc)
    ? screenshotSrc
    : `data:image/png;base64,${screenshotSrc ?? ""}`;

  return (
    <div className="flex h-full min-h-0 w-full flex-col text-muted">
      <BrowserChromeBar url={url} hasPage={hasPage} />
      <div className="flex min-h-0 flex-1 flex-col overflow-y-auto scrollbar-hide bg-surface">
        {screenshotSrc ? (
          <BrowserSnapshot src={imgSrc} />
        ) : (
          <EmptyBrowserMessage />
        )}
      </div>
    </div>
  );
}
