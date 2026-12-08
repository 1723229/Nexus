import styles from "./mcp-registry.module.css";
import formStyles from "#/components/features/skills/resource-form.module.css";
import { I18nKey } from "#/i18n/declaration";
import { useTranslation } from "react-i18next";
import React from "react";
import {
  ChevronDown,
  Braces,
  FolderOpen,
  GitFork,
  LayoutGrid,
  Radio,
  Search,
} from "lucide-react";
import type {
  McpServerInput,
  McpTransport,
  OAuthClient,
} from "#/api/mcp-registry/mcp-registry.api";
import { resourceField } from "#/components/features/skills/resource-controls";
import { BrandButton } from "#/components/features/settings/brand-button";
import {
  EMPTY_MCP_FORM,
  validateForm,
  type McpFormValues,
} from "#/utils/mcp-registry-form";

const serverExample = JSON.stringify({
  mcpServers: { example: { command: "example", args: [] } },
});

function pairs(value: unknown): string {
  if (value === undefined) return "";
  if (
    !value ||
    typeof value !== "object" ||
    Array.isArray(value) ||
    Object.entries(value).some(([k, v]) => !k || typeof v !== "string")
  )
    throw Error();
  return Object.entries(value)
    .map(([k, v]) => `${k}=${v}`)
    .join("\n");
}
export function previewServer(text: string): {
  form: McpFormValues;
  oauth?: OAuthClient;
} {
  const json = JSON.parse(text);
  if (!json || Array.isArray(json) || typeof json !== "object") throw Error();
  const entries = json.mcpServers && Object.entries(json.mcpServers);
  if (entries && entries.length !== 1) throw Error();
  const item: Partial<McpServerInput> = entries ? entries[0][1] : json;
  if (
    !item ||
    typeof item !== "object" ||
    Object.keys(item).some(
      (key) =>
        ![
          "name",
          "transport",
          "type",
          "scope",
          "command",
          "args",
          "env",
          "headers",
          "url",
          "timeout",
          "oauth",
        ].includes(key),
    )
  )
    throw Error();
  const name = entries ? entries[0][0] : item.name;
  const alternate = (item as { type?: string }).type;
  const declared = item.transport ?? alternate;
  const transport = (
    declared === "streamable-http" || declared === "shttp"
      ? "http"
      : (declared ?? (item.command ? "stdio" : "http"))
  ) as McpTransport;
  if (
    !["stdio", "http", "sse"].includes(transport) ||
    typeof name !== "string" ||
    (item.scope != null && item.scope !== "global" && item.scope !== "user") ||
    (item.args &&
      (!Array.isArray(item.args) ||
        item.args.some((s) => typeof s !== "string")))
  )
    throw Error();
  if (
    transport === "stdio"
      ? !!(item.url || item.headers || item.oauth)
      : !!(item.command || item.args || item.env)
  )
    throw Error();
  const form = {
    ...EMPTY_MCP_FORM,
    scope: item.scope ?? EMPTY_MCP_FORM.scope,
    name,
    transport,
    command: item.command ?? "",
    args: (item.args ?? []).join("\n"),
    url: item.url ?? "",
    env: pairs(item.env),
    headers: pairs(item.headers),
    timeout: item.timeout ? String(item.timeout) : "",
  };
  if (validateForm(form)) throw Error();
  return { form, oauth: item.oauth };
}

export function McpTemplates({
  apply,
}: {
  apply: (values: McpFormValues, oauth?: OAuthClient) => void;
}) {
  const { t } = useTranslation("nexus");
  const [search, setSearch] = React.useState("");
  const [text, setText] = React.useState("");
  const [error, setError] = React.useState(false);
  const templates: {
    name: string;
    description: string;
    transport: McpTransport;
    icon: typeof FolderOpen;
    settings: Partial<McpFormValues>;
  }[] = [
    {
      name: "Filesystem",
      icon: FolderOpen,
      description: t(I18nKey.RESOURCE$SANDBOX_WORKSPACE_FILES),
      transport: "stdio",
      settings: {
        name: "filesystem",
        command: "mcp-server-filesystem",
        args: "/workspace",
      },
    },
    {
      name: "GitHub",
      icon: GitFork,
      description: t(I18nKey.RESOURCE$REPOSITORIES_AND_ISSUES),
      transport: "http",
      settings: { name: "github", url: "https://api.githubcopilot.com/mcp/" },
    },
    {
      name: "SSE",
      icon: Radio,
      description: t(I18nKey.RESOURCE$CUSTOM_EVENT_STREAM_ENDPOINT),
      transport: "sse",
      settings: { name: "events", url: "" },
    },
  ];
  const query = search.trim().toLowerCase();
  const matches = templates.filter(({ name, transport, description }) =>
    `${name} ${transport} ${description}`.toLowerCase().includes(query),
  );
  return (
    <details
      data-testid="mcp-template-picker"
      className={formStyles.disclosure}
      open
    >
      <summary>
        <LayoutGrid size={15} aria-hidden />
        {t(I18nKey.RESOURCE$CHOOSE_A_TEMPLATE_OR_PASTE_JSON)}
        <ChevronDown size={15} aria-hidden />
      </summary>
      <div className="grid gap-3 p-3">
        <label className="relative block max-w-sm">
          <Search
            size={15}
            aria-hidden
            className="pointer-events-none absolute start-3 top-1/2 -translate-y-1/2 text-muted"
          />
          <input
            data-testid="mcp-template-search"
            type="search"
            className={`${resourceField} ps-9`}
            value={search}
            aria-label={t(
              I18nKey.RESOURCE$FILTER_BY_NAME_TRANSPORT_OR_CAPABILITY,
            )}
            placeholder={t(
              I18nKey.RESOURCE$FILTER_BY_NAME_TRANSPORT_OR_CAPABILITY,
            )}
            onChange={(e) => setSearch(e.target.value)}
          />
        </label>
        {matches.length ? (
          <div className="grid min-w-0 gap-2 sm:grid-cols-3">
            {matches.map(
              ({ name, icon: Icon, transport, description, settings }) => (
                <button
                  key={name}
                  type="button"
                  className={styles.pickerItem}
                  onClick={() =>
                    apply({
                      ...EMPTY_MCP_FORM,
                      ...settings,
                      transport,
                    })
                  }
                >
                  <span className="flex min-w-0 flex-wrap items-center gap-2 text-sm">
                    <Icon
                      size={15}
                      className="shrink-0 text-text-secondary"
                      aria-hidden
                    />
                    <strong className="min-w-0 flex-1 wrap-anywhere">
                      {name}
                    </strong>
                    <span className={styles.transport}>{transport}</span>
                  </span>
                  <small className="text-muted">{description}</small>
                </button>
              ),
            )}
          </div>
        ) : (
          <p role="status" className="px-2 py-1 text-sm text-muted">
            {t(I18nKey.COMMON$NO_RESULTS)}
          </p>
        )}
        <details className={formStyles.disclosure}>
          <summary>
            <Braces size={15} aria-hidden />
            JSON
            <ChevronDown size={15} aria-hidden />
          </summary>
          <div className="grid gap-2 p-3">
            <textarea
              data-testid="mcp-json"
              className={`${resourceField} min-h-24 resize-y font-mono`}
              aria-label="JSON"
              aria-invalid={error}
              value={text}
              placeholder={serverExample}
              onChange={(e) => {
                setText(e.target.value);
                setError(false);
              }}
            />
            <BrandButton
              type="button"
              variant="secondary"
              testId="mcp-json-preview"
              onClick={() => {
                try {
                  const parsed = previewServer(text);
                  apply(parsed.form, parsed.oauth);
                  setText("");
                  setError(false);
                } catch {
                  setError(true);
                }
              }}
            >
              {t(I18nKey.RESOURCE$PREVIEW_IN_EDITOR)}
            </BrandButton>
            {error && (
              <p role="alert" className="text-xs text-feedback-error">
                {t(I18nKey.RESOURCE$ENTER_ONE_VALID_MCP_SERVER_DEFINITION)}
              </p>
            )}
          </div>
        </details>
      </div>
    </details>
  );
}
