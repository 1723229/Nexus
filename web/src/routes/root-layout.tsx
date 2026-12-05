import React from "react";
import {
  useRouteError,
  isRouteErrorResponse,
  Outlet,
  useLocation,
} from "react-router";
import { useTranslation } from "react-i18next";
import { I18nKey } from "#/i18n/declaration";
import i18n from "#/i18n";
import { Sidebar } from "#/components/features/sidebar/sidebar";
import {
  SidebarMobileNavProvider,
  useSidebarMobileNav,
} from "#/components/features/sidebar/sidebar-mobile-nav-context";
import { SidebarMobileMenuBar } from "#/components/features/sidebar/sidebar-mobile-menu-bar";
import { useSettings } from "#/hooks/query/use-settings";
import {
  SIDEBAR_RAIL_COLLAPSE_MAX_WIDTH,
  useBreakpoint,
} from "#/hooks/use-breakpoint";

import { useSyncDocumentLanguage } from "#/hooks/use-sync-document-language";
import { useAppTitle } from "#/hooks/use-app-title";
import { ReactRouterNavigationProvider } from "./react-router-navigation-provider";
import { OnboardingHost } from "#/components/features/onboarding";
import { isOnboardingPreviewActive } from "#/components/features/onboarding/onboarding-preview";
import { cn } from "#/utils/utils";

const CommandMenu = React.lazy(() =>
  import("#/components/features/command-menu/command-menu").then((m) => ({
    default: m.CommandMenu,
  })),
);
function MobileNavBackgroundContent({
  children,
}: {
  children: React.ReactNode;
}) {
  const { isOpen } = useSidebarMobileNav();
  const isMobileDrawerPresentation = useBreakpoint(
    SIDEBAR_RAIL_COLLAPSE_MAX_WIDTH,
  );
  const shouldHideForMobileDrawer = isOpen && isMobileDrawerPresentation;

  return (
    <div
      data-testid="mobile-nav-background-content"
      className="flex min-h-0 flex-col w-full min-w-0 h-full gap-3"
      inert={shouldHideForMobileDrawer ? true : undefined}
      aria-hidden={shouldHideForMobileDrawer ? true : undefined}
    >
      {children}
    </div>
  );
}

function ErrorShell({ children }: { children: React.ReactNode }) {
  return <div>{children}</div>;
}

export function ErrorBoundary() {
  const error = useRouteError();
  const { t } = useTranslation("nexus");

  if (isRouteErrorResponse(error)) {
    return (
      <ErrorShell>
        <h1>{error.status}</h1>
        <p>{error.statusText}</p>
        <pre>
          {error.data instanceof Object
            ? JSON.stringify(error.data)
            : error.data}
        </pre>
      </ErrorShell>
    );
  }
  if (error instanceof Error) {
    return (
      <ErrorShell>
        <h1>{t(I18nKey.ERROR$GENERIC)}</h1>
        <pre>{error.message}</pre>
      </ErrorShell>
    );
  }

  return (
    <ErrorShell>
      <h1>{t(I18nKey.ERROR$UNKNOWN)}</h1>
    </ErrorShell>
  );
}

export default function MainApp() {
  return <MainAppContent />;
}

function DocumentTitle() {
  const appTitle = useAppTitle();
  return <title>{appTitle}</title>;
}

function MainAppContent() {
  const location = useLocation();
  const { data: settings } = useSettings();

  React.useEffect(() => {
    if (settings?.language) {
      i18n.changeLanguage(settings.language);
    }
  }, [settings?.language]);
  useSyncDocumentLanguage();

  const isConversationRoute = /^\/conversations\/[^/]+/.test(location.pathname);
  const hideMobileSidebarMenuBar = isConversationRoute;
  const showOnboardingPreview = isOnboardingPreviewActive(location.search);

  return (
    <ReactRouterNavigationProvider>
      <SidebarMobileNavProvider>
        <div
          data-testid="root-layout"
          className="app-shell-safe-area h-dvh lg:min-w-5xl flex flex-col md:flex-row bg-canvas-base overflow-hidden p-0"
        >
          <DocumentTitle />
          <Sidebar />

          <MobileNavBackgroundContent>
            {!hideMobileSidebarMenuBar ? <SidebarMobileMenuBar /> : null}
            <div
              id="root-outlet"
              className={cn(
                "relative min-h-0 flex-1 px-0 custom-scrollbar",
                isConversationRoute ? "overflow-hidden" : "overflow-auto",
              )}
            >
              <Outlet />
            </div>
          </MobileNavBackgroundContent>
        </div>
        <React.Suspense fallback={null}>
          <CommandMenu />
        </React.Suspense>
        {showOnboardingPreview ? <OnboardingHost /> : null}
      </SidebarMobileNavProvider>
    </ReactRouterNavigationProvider>
  );
}
