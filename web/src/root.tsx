import {
  Links,
  LinksFunction,
  Meta,
  MetaFunction,
  Outlet,
  Scripts,
  ScrollRestoration,
} from "react-router";
import "./tailwind.css";
import "./index.css";
import React from "react";
import { Toaster } from "react-hot-toast";
import { TOAST_OPTIONS } from "#/utils/custom-toast-handlers";
import { AgentServerUIRoot } from "#/components/providers";
import { AuthGate } from "#/components/features/auth/auth-gate";
import { VoiceProvider } from "#/components/features/chat/voice-provider";
import { buildAppPath } from "#/utils/base-path";
import {
  applyColorTheme,
  COLOR_THEME_BOOTSTRAP_SCRIPT,
  readPersistedColorTheme,
} from "#/themes/color-themes";

/** Applies the persisted palette before paint; useEffect lands a frame late. */
function ColorThemeApplier() {
  React.useLayoutEffect(() => {
    applyColorTheme(readPersistedColorTheme());
  }, []);
  return null;
}

export function Layout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="zh-CN" suppressHydrationWarning>
      <head>
        <meta charSet="utf-8" />
        <meta
          name="viewport"
          content="width=device-width, initial-scale=1, viewport-fit=cover"
        />
        <Meta />
        <Links />
        <script
          dangerouslySetInnerHTML={{ __html: COLOR_THEME_BOOTSTRAP_SCRIPT }}
        />
      </head>
      <body data-agent-server-ui="" className="m-0">
        <AgentServerUIRoot contentClassName="h-dvh min-h-0">
          <ColorThemeApplier />
          {children}
          <Toaster toastOptions={TOAST_OPTIONS} />
          <div id="modal-portal-exit" />
        </AgentServerUIRoot>
        <ScrollRestoration />
        <Scripts />
      </body>
    </html>
  );
}

export const links: LinksFunction = () => [
  {
    rel: "icon",
    type: "image/svg+xml",
    href: buildAppPath("/favicon.svg"),
  },
  {
    rel: "manifest",
    href: buildAppPath("/site.webmanifest"),
  },
];

export const meta: MetaFunction = () => [
  { title: "Nexus" },
  { name: "description", content: "Let's Start Building!" },
];

export default function App() {
  return (
    <AuthGate>
      <VoiceProvider>
        <Outlet />
      </VoiceProvider>
    </AuthGate>
  );
}
