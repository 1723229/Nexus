import React from "react";
import { useTranslation } from "react-i18next";
import { HttpError } from "@nexus/client";
import {
  ExtensionsNavigation,
  ExtensionsCompactNavigation,
} from "#/components/features/skills/extensions-navigation";
import {
  RegistryScopeFilter,
  type ScopeFilter,
} from "#/components/features/skills/registry-scope-filter";
import { I18nKey } from "#/i18n/declaration";
import { BrandButton } from "#/components/features/settings/brand-button";
import { McpRegistryCard } from "#/components/features/mcp-page/mcp-registry-card";
import { McpRegistryEditor } from "#/components/features/mcp-page/mcp-registry-editor";
import { useCurrentUser } from "#/hooks/query/use-current-user";
import {
  useMcpRegistryMutations,
  useMcpServers,
} from "#/hooks/query/use-mcp-registry";
import { displayErrorToast } from "#/utils/custom-toast-handlers";
import { settingsLikeMainScrollClassName } from "#/utils/settings-like-page-layout-classes";
import {
  extensionModuleCardGridClassName,
  extensionModuleEmptyStateClassName,
} from "#/utils/extension-module-card-classes";
import type {
  McpBinding,
  McpServer,
} from "#/api/mcp-registry/mcp-registry.api";

export default function MCPPage() {
  const { t } = useTranslation("nexus");
  const { data: user, isLoading: userLoading } = useCurrentUser();
  const { data: servers, isLoading } = useMcpServers();
  const { setEnabled } = useMcpRegistryMutations();
  const [editing, setEditing] = React.useState<McpServer | "new" | null>(null);

  const [scope, setScope] = React.useState<ScopeFilter>("all");
  const isAdmin = user?.is_superuser === true;

  const toggle = (binding: McpBinding, enabled: boolean) =>
    setEnabled.mutate(
      { bindingId: binding.id, enabled },
      {
        onError: (error) =>
          displayErrorToast(
            (error instanceof HttpError ? error.detail : undefined) ??
              t(I18nKey.ERROR$GENERIC),
          ),
      },
    );

  const shell = (children: React.ReactNode) => (
    <div
      data-testid="mcp-page"
      className="flex h-full gap-4 lg:gap-10 lg:pl-10"
    >
      <ExtensionsNavigation />
      {children}
    </div>
  );

  // Who may change what depends on who is asking, so wait until that is known.
  if (isLoading || userLoading || !servers) {
    return shell(
      <div className="flex h-full flex-1 items-center justify-center px-4 lg:px-0">
        <div className="h-8 w-8 animate-spin rounded-full border-2 border-transparent border-t-contrast" />
      </div>,
    );
  }

  const visibleScope = scope === "all" ? "user" : scope;
  const visibleServers = servers.flatMap((server) => {
    const binding =
      server.bindings.find((item) => item.scope === visibleScope) ??
      (scope === "all"
        ? server.bindings.find((item) => item.scope === "global")
        : undefined);
    return binding ? [{ server, binding }] : [];
  });

  return shell(
    <main className={settingsLikeMainScrollClassName}>
      <div className="mx-auto flex w-full min-w-0 max-w-200 flex-col gap-6">
        <ExtensionsCompactNavigation />
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="min-w-0 flex-1 basis-64 space-y-1">
            <h2 className="text-xl font-medium leading-6 text-foreground">
              {t(I18nKey.SETTINGS$MCP_TITLE)}
            </h2>
            <div className="max-w-2xl text-sm text-tertiary-light">
              {t(I18nKey.MCP$NEXUS_PAGE_DESCRIPTION)}
            </div>
          </div>
          <BrandButton
            type="button"
            variant="secondary"
            testId="mcp-add-custom-server"
            className="flex-shrink-0 whitespace-nowrap"
            onClick={() => setEditing("new")}
          >
            {t(I18nKey.MCP$ADD_CUSTOM)}
          </BrandButton>
        </div>

        <section className="flex flex-col gap-3">
          <h2 className="text-base font-semibold text-foreground">
            {t(I18nKey.MCP$INSTALLED_TITLE)}
          </h2>
          <RegistryScopeFilter value={scope} onChange={setScope} />
          {visibleServers.length === 0 ? (
            <div
              data-testid="mcp-installed-empty"
              className={extensionModuleEmptyStateClassName}
            >
              <p className="text-sm text-contrast">
                {t(
                  scope === "all"
                    ? I18nKey.MCP$NEXUS_EMPTY
                    : I18nKey.COMMON$NO_RESULTS,
                )}
              </p>
            </div>
          ) : (
            <div className={extensionModuleCardGridClassName}>
              {visibleServers.map(({ server, binding }) => (
                <McpRegistryCard
                  key={`${server.id}-${binding.id}`}
                  server={server}
                  binding={binding}
                  canSwitch={binding.scope === "user" || isAdmin}
                  onEdit={() => setEditing(server)}
                  onToggleEnabled={(enabled) => toggle(binding, enabled)}
                />
              ))}
            </div>
          )}
        </section>
      </div>

      {editing ? (
        <McpRegistryEditor
          server={editing === "new" ? undefined : editing}
          canWriteGlobal={isAdmin}
          canChange={
            editing === "new" || isAdmin || editing.created_by === user?.id
          }
          onClose={() => setEditing(null)}
        />
      ) : null}
    </main>,
  );
}
