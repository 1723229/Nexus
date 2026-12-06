import styles from "./mcp-registry.module.css";
import { ChevronRight } from "lucide-react";
import { useTranslation } from "react-i18next";
import { I18nKey } from "#/i18n/declaration";
import { CirclePlusCheckToggle } from "#/components/shared/buttons/circle-plus-check-toggle";
import type {
  McpBinding,
  McpServer,
} from "#/api/mcp-registry/mcp-registry.api";

interface McpRegistryCardProps {
  server: McpServer;
  binding: McpBinding;
  editDisabled: boolean;
  onEdit: () => void;
  onToggleEnabled: (enabled: boolean) => void;
}

/** OpenDesign's installed-server row, with the effective Nexus binding. */
export function McpRegistryCard({
  server,
  binding,
  editDisabled,
  onEdit,
  onToggleEnabled,
}: McpRegistryCardProps) {
  const { t } = useTranslation("nexus");
  const detail =
    server.transport === "stdio"
      ? [server.command, ...server.args].join(" ").trim()
      : server.url;
  return (
    <div
      className={styles.row}
      data-testid="mcp-server-item"
      data-server-id={server.id}
    >
      <CirclePlusCheckToggle
        testId={`mcp-installed-toggle-${server.id}`}
        isSelected={binding.enabled}
        onToggle={onToggleEnabled}
        enableLabelKey={I18nKey.MCP$TOGGLE_ENABLE_SERVER}
        disableLabelKey={I18nKey.MCP$TOGGLE_DISABLE_SERVER}
        disableTooltipKey={I18nKey.COMMON$DISABLE}
      />
      <button
        type="button"
        className={styles.summary}
        disabled={editDisabled}
        onClick={onEdit}
        aria-label={t(I18nKey.MCP$EDIT_SERVER_ARIA, { name: server.name })}
      >
        <span className="min-w-0 flex-1">
          <strong className="block truncate">{server.name}</strong>
          <small
            className="block truncate text-muted"
            data-testid={`mcp-server-detail-${server.id}`}
            title={detail ?? undefined}
          >
            {detail}
          </small>
        </span>
        <span className={styles.transport}>{server.transport}</span>
        <span
          className="shrink-0 text-xs text-muted"
          data-testid={`mcp-scope-${server.id}`}
        >
          {t(
            binding.scope === "global"
              ? I18nKey.MCP$SCOPE_BADGE_GLOBAL
              : I18nKey.MCP$SCOPE_BADGE_USER,
          )}
        </span>
        <ChevronRight size={15} aria-hidden />
      </button>
    </div>
  );
}
