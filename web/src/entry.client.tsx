import { HydratedRouter } from "react-router/dom";
import { startTransition, StrictMode } from "react";
import { hydrateRoot } from "react-dom/client";
import { AppProviders } from "./components/providers";
import { waitForI18n } from "./i18n";
import { withBasePathSlash } from "./utils/base-path-url";

// The router only matches the bare base path with a trailing slash, so add it
// before hydrating.
const slashedUrl = withBasePathSlash(window.location, import.meta.env.BASE_URL);
if (slashedUrl) {
  window.history.replaceState(window.history.state, "", slashedUrl);
}

waitForI18n().then(() =>
  startTransition(() => {
    hydrateRoot(
      document,
      <StrictMode>
        <AppProviders>
          <HydratedRouter />
        </AppProviders>
      </StrictMode>,
    );
  }),
);
