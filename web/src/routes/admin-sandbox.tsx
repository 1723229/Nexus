import React from "react";
import { useTranslation } from "react-i18next";
import { EventsPanel } from "#/components/features/sandbox-admin/events-panel";
import { InstancesPanel } from "#/components/features/sandbox-admin/instances-panel";
import { LimitsPanel } from "#/components/features/sandbox-admin/limits-panel";
import { QueryFeedback } from "#/components/shared/query-feedback";
import { useCurrentUser } from "#/hooks/query/use-current-user";
import { I18nKey } from "#/i18n/declaration";
import { cn } from "#/utils/utils";

// The sandbox image profiles (SandboxProfilesPanel) are not a tab: they stay hidden for now.
const TABS = [
  { id: "limits", label: I18nKey.SBOXADM$TAB_LIMITS, panel: LimitsPanel },
  { id: "running", label: I18nKey.SBOXADM$TAB_RUNNING, panel: InstancesPanel },
  { id: "events", label: I18nKey.SBOXADM$TAB_EVENTS, panel: EventsPanel },
] as const;

type TabId = (typeof TABS)[number]["id"];

/** The administrator's view of the sandboxes: their limits, what is running and what has happened. */
export default function AdminSandbox() {
  const { t } = useTranslation("nexus");
  const { data: user } = useCurrentUser();
  const [active, setActive] = React.useState<TabId>("limits");
  const tabs = React.useRef<Record<string, HTMLButtonElement | null>>({});

  if (!user) return <QueryFeedback />;
  if (user.is_superuser !== true) {
    return (
      <p data-testid="sandbox-admin-only" className="text-sm text-contrast">
        {t(I18nKey.SBOX$ADMIN_ONLY)}
      </p>
    );
  }

  const move = (event: React.KeyboardEvent, from: number) => {
    const to =
      event.key === "ArrowRight"
        ? (from + 1) % TABS.length
        : event.key === "ArrowLeft"
          ? (from + TABS.length - 1) % TABS.length
          : event.key === "Home"
            ? 0
            : event.key === "End"
              ? TABS.length - 1
              : null;
    if (to === null) return;
    event.preventDefault();
    setActive(TABS[to].id);
    tabs.current[TABS[to].id]?.focus();
  };
  const Panel = TABS.find((tab) => tab.id === active)?.panel ?? LimitsPanel;

  return (
    <div data-testid="sandbox-page" className="flex flex-col gap-6">
      <div
        role="tablist"
        aria-label={t(I18nKey.SBOXADM$NAV)}
        className="grid grid-cols-3 rounded-full bg-surface-raised p-1 text-center text-sm font-medium text-muted"
      >
        {TABS.map((tab, index) => (
          <button
            key={tab.id}
            ref={(node) => {
              tabs.current[tab.id] = node;
            }}
            type="button"
            role="tab"
            id={`sandbox-tab-${tab.id}`}
            data-testid={`sandbox-tab-${tab.id}`}
            aria-selected={active === tab.id}
            aria-controls="sandbox-tabpanel"
            tabIndex={active === tab.id ? 0 : -1}
            onClick={() => setActive(tab.id)}
            onKeyDown={(event) => move(event, index)}
            className={cn(
              "rounded-full px-2 py-2 hover:text-contrast",
              active === tab.id && "bg-canvas-base text-contrast shadow-sm",
            )}
          >
            {t(tab.label)}
          </button>
        ))}
      </div>
      <div
        role="tabpanel"
        id="sandbox-tabpanel"
        aria-labelledby={`sandbox-tab-${active}`}
      >
        <Panel />
      </div>
    </div>
  );
}
