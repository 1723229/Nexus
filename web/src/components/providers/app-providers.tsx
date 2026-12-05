import React from "react";
import { QueryClientProvider } from "@tanstack/react-query";
import { I18nextProvider } from "react-i18next";
import { getDefaultQueryClient } from "#/query-client-config";
import { I18N_NAMESPACE, getDefaultI18n } from "#/i18n";
import { ActiveBackendProvider } from "#/contexts/active-backend-context";

/** What every page needs: translations, the query cache and the backend the page talks to. */
export function AppProviders({ children }: { children: React.ReactNode }) {
  return (
    <I18nextProvider i18n={getDefaultI18n()} defaultNS={I18N_NAMESPACE}>
      <QueryClientProvider client={getDefaultQueryClient()}>
        <ActiveBackendProvider>{children}</ActiveBackendProvider>
      </QueryClientProvider>
    </I18nextProvider>
  );
}
