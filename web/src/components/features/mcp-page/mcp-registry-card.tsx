import React from "react";
import { Puzzle } from "lucide-react";
import { useTranslation } from "react-i18next";
import { I18nKey } from "#/i18n/declaration";
import { McpLogoBadge } from "#/components/features/mcp-logo-badge";
import { CirclePlusCheckToggle } from "#/components/shared/buttons/circle-plus-check-toggle";
import { cn } from "#/utils/utils";
import {
  extensionModuleCardInteractiveClassName,
  extensionModuleCardSurfaceClassName,
} from "#/utils/extension-module-card-classes";
import type {
  McpBinding,
  McpServer,
} from "#/api/mcp-registry/mcp-registry.api";

interface McpRegistryCardProps {
  server: McpServer;
  /** The binding the card switches on and off; the account's own, else the global one. */
  binding: McpBinding;
  /** Whether the account may switch this binding (a global one only by an administrator). */
  canSwitch: boolean;
  onEdit: () => void;
  onToggleEnabled: (enabled: boolean) => void;
}

const TRANSPORT_LABEL = { stdio: "STDIO", http: "HTTP", sse: "SSE" } as const;

function detailLine(server: McpServer): string {
  if (server.transport === "stdio") {
    return [server.command ?? "", ...server.args].join(" ").trim();
  }
  return server.url ?? "";
}

/** One server of the registry, with the scope it is in force in and its on/off switch. */
export function McpRegistryCard({
  server,
  binding,
  canSwitch,
  onEdit,
  onToggleEnabled,
}: McpRegistryCardProps) {
  const { t } = useTranslation("nexus");
  const detail = detailLine(server);
  const scopeLabel =
    binding.scope === "global"
      ? t(I18nKey.MCP$SCOPE_BADGE_GLOBAL)
      : t(I18nKey.MCP$SCOPE_BADGE_USER);

  const handleKeyDown = (event: React.KeyboardEvent) => {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      onEdit();
    }
  };

  return (
    <div
      data-testid="mcp-server-item"
      data-server-id={server.id}
      role="button"
      tabIndex={0}
      onClick={onEdit}
      onKeyDown={handleKeyDown}
      aria-label={t(I18nKey.MCP$EDIT_SERVER_ARIA, { name: server.name })}
      className={cn(
        "flex min-h-33 flex-col overflow-hidden p-4 text-left",
        extensionModuleCardSurfaceClassName,
        extensionModuleCardInteractiveClassName,
      )}
    >
      <div className="flex items-start gap-3">
        <McpLogoBadge fallback={<Puzzle strokeWidth={2.25} />} />
        <div className="flex min-w-0 flex-1 flex-col gap-3">
          <header className="flex items-start justify-between gap-3">
            <div className="min-w-0 flex-1">
              <h3
                className="truncate text-sm font-semibold"
                title={server.name}
              >
                {server.name}
              </h3>
              <p className="mt-0.5 text-xs text-tertiary-alt">
                {TRANSPORT_LABEL[server.transport]}
                {" · "}
                <span data-testid={`mcp-scope-${server.id}`}>{scopeLabel}</span>
              </p>
            </div>
            {canSwitch ? (
              // The switch must not open the editor the card itself opens.
              <div
                onClick={(event) => event.stopPropagation()}
                onKeyDown={(event) => event.stopPropagation()}
              >
                <CirclePlusCheckToggle
                  testId={`mcp-installed-toggle-${server.id}`}
                  isSelected={binding.enabled}
                  onToggle={onToggleEnabled}
                  enableLabelKey={I18nKey.MCP$TOGGLE_ENABLE_SERVER}
                  disableLabelKey={I18nKey.MCP$TOGGLE_DISABLE_SERVER}
                  disableTooltipKey={I18nKey.COMMON$DISABLE}
                />
              </div>
            ) : null}
          </header>
          {detail ? (
            <p
              data-testid={`mcp-server-detail-${server.id}`}
              className="truncate text-xs text-tertiary-alt"
              title={detail}
            >
              {detail}
            </p>
          ) : null}
        </div>
      </div>
    </div>
  );
}
