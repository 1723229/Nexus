import React from "react";
import { Plus, Search } from "lucide-react";
import styles from "#/components/features/mcp-page/mcp-registry.module.css";
import { useTranslation } from "react-i18next";
import { useQueryClient } from "@tanstack/react-query";
import McpService from "#/api/mcp-registry/mcp-registry.api";
import {
  resourceField,
  resourceButton,
} from "#/components/features/skills/resource-controls";
import { QueryFeedback } from "#/components/shared/query-feedback";
import { HttpError } from "@nexus/client";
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
import { extensionModuleEmptyStateClassName } from "#/utils/extension-module-card-classes";
import type {
  McpBinding,
  McpServer,
} from "#/api/mcp-registry/mcp-registry.api";

export default function MCPPage() {
  const { t } = useTranslation("nexus");
  const identity = useCurrentUser();
  const user = identity.data;
  const registry = useMcpServers();
  const servers = registry.data;
  const { setEnabled } = useMcpRegistryMutations();
  const [editing, setEditing] = React.useState<McpServer | "new" | null>(null);
  const main = React.useRef<HTMLElement>(null);
  const directoryPosition = React.useRef<{
    serverId?: number;
    top: number;
  } | null>(null);
  const openEditor = (server: McpServer | "new") => {
    directoryPosition.current = {
      serverId: server === "new" ? undefined : server.id,
      top: main.current?.scrollTop ?? 0,
    };
    setEditing(server);
  };
  React.useLayoutEffect(() => {
    const position = directoryPosition.current;
    if (!main.current || !position) return;
    if (editing) {
      main.current.scrollTop = 0;
    } else {
      main.current.scrollTop = position.top;
      const previous = main.current.querySelector<HTMLButtonElement>(
        position.serverId === undefined
          ? '[data-testid="mcp-add-custom-server"]'
          : `[data-testid="mcp-edit-${position.serverId}"]`,
      );
      (
        previous ??
        main.current.querySelector<HTMLButtonElement>(
          '[data-testid="mcp-add-custom-server"]',
        )
      )?.focus({ preventScroll: true });
      directoryPosition.current = null;
    }
  }, [editing]);
  const cache = useQueryClient();
  const [search, setSearch] = React.useState("");
  const changePersonal = async (op: Promise<unknown>) => {
    try {
      await op;
      await cache.invalidateQueries({ queryKey: ["mcp-registry"] });
    } catch {
      displayErrorToast(t(I18nKey.ERROR$GENERIC));
    }
  };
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
    <div data-testid="mcp-page" className="flex h-full flex-col gap-2 lg:px-6">
      {children}
    </div>
  );

  // Who may change what depends on who is asking, so wait until that is known.
  if (registry.isError || identity.isError)
    return shell(
      <QueryFeedback
        onRetry={() => {
          void registry.refetch();
          void identity.refetch();
        }}
      />,
    );
  if (!servers || identity.isLoading) return shell(<QueryFeedback />);

  const visibleScope = scope === "all" ? "user" : scope;
  const visibleServers = servers.flatMap((server) => {
    const binding =
      server.bindings.find((item) => item.scope === visibleScope) ??
      (scope === "all"
        ? server.bindings.find((item) => item.scope === "global")
        : undefined);
    return binding &&
      `${server.name} ${server.description ?? ""} ${server.transport}`
        .toLowerCase()
        .includes(search.trim().toLowerCase())
      ? [{ server, binding }]
      : [];
  });

  const activeEditor = editing && (
    <McpRegistryEditor
      key={editing === "new" ? "new" : editing.id}
      server={editing === "new" ? undefined : editing}
      canWriteGlobal={isAdmin}
      canChange={
        editing === "new" || isAdmin || editing.created_by === user?.id
      }
      onClose={() => setEditing(null)}
    />
  );
  if (editing)
    return shell(
      <main ref={main} className={settingsLikeMainScrollClassName}>
        {activeEditor}
      </main>,
    );

  return shell(
    <main ref={main} className={settingsLikeMainScrollClassName}>
      <div className={`${styles.directory} flex min-w-0 flex-col gap-6`}>
        <div className="flex flex-wrap items-start justify-between gap-4">
          <h2 className="min-w-0 flex-1 text-xl font-bold leading-6 text-foreground">
            {t(I18nKey.SETTINGS$MCP_TITLE)}
          </h2>
          <BrandButton
            type="button"
            variant="primary"
            startContent={<Plus size={16} aria-hidden />}
            testId="mcp-add-custom-server"
            className="flex-shrink-0 whitespace-nowrap"
            onClick={() => openEditor("new")}
          >
            {t(I18nKey.MCP$ADD_CUSTOM)}
          </BrandButton>
        </div>

        <section
          aria-label={t(I18nKey.MCP$INSTALLED_TITLE)}
          className="flex flex-col gap-4"
        >
          <div className="flex flex-wrap items-center justify-between gap-3">
            <RegistryScopeFilter value={scope} onChange={setScope} />
            <label className="relative w-full sm:max-w-80">
              <Search
                size={15}
                aria-hidden
                className="pointer-events-none absolute start-3 top-1/2 -translate-y-1/2 text-muted"
              />
              <input
                type="search"
                data-testid="mcp-search"
                className={`${resourceField} ps-9`}
                aria-label={t(I18nKey.RESOURCE$SEARCH_SERVERS)}
                placeholder={t(I18nKey.RESOURCE$FILTER_BY_NAME_OR_TRANSPORT)}
                value={search}
                onChange={(e) => setSearch(e.target.value)}
              />
            </label>
          </div>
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
            <div className={styles.rows}>
              {visibleServers.map(({ server, binding }) => {
                const personal = server.bindings.find(
                  (item) => item.scope === "user",
                );
                const personalToggle = !isAdmin && binding.scope === "global";
                return (
                  <div key={server.id}>
                    <McpRegistryCard
                      key={`${server.id}-${binding.id}`}
                      server={server}
                      binding={
                        personalToggle && personal
                          ? { ...binding, enabled: personal.enabled }
                          : binding
                      }
                      onEdit={() => openEditor(server)}
                      onToggleEnabled={(enabled) =>
                        personalToggle
                          ? void changePersonal(
                              personal
                                ? McpService.setEnabled(personal.id, enabled)
                                : McpService.bindPersonal(server.id, enabled),
                            )
                          : toggle(binding, enabled)
                      }
                    />
                    {binding.scope === "user" &&
                      server.bindings.some((b) => b.scope === "global") && (
                        <button
                          type="button"
                          className={resourceButton}
                          onClick={() =>
                            void changePersonal(McpService.inherit(binding.id))
                          }
                        >
                          {t(I18nKey.RESOURCE$RESTORE_GLOBAL_DEFAULT)}
                        </button>
                      )}
                  </div>
                );
              })}
            </div>
          )}
        </section>
      </div>
    </main>,
  );
}
