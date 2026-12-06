import styles from "./mcp-registry.module.css";
import { I18nKey } from "#/i18n/declaration";
import { useTranslation } from "react-i18next";
import React from "react";
import type {
  McpServerInput,
  McpTransport,
  OAuthClient,
} from "#/api/mcp-registry/mcp-registry.api";
import {
  resourceButton,
  resourceField,
} from "#/components/features/skills/resource-controls";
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
    settings: Partial<McpFormValues>;
  }[] = [
    {
      name: "Filesystem",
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
      description: t(I18nKey.RESOURCE$REPOSITORIES_AND_ISSUES),
      transport: "http",
      settings: { name: "github", url: "https://api.githubcopilot.com/mcp/" },
    },
    {
      name: "SSE",
      description: t(I18nKey.RESOURCE$CUSTOM_EVENT_STREAM_ENDPOINT),
      transport: "sse",
      settings: { name: "events", url: "" },
    },
  ];
  return (
    <details
      data-testid="mcp-template-picker"
      className="mb-4 rounded-lg border border-border p-3"
      open
    >
      <summary>{t(I18nKey.RESOURCE$CHOOSE_A_TEMPLATE_OR_PASTE_JSON)}</summary>
      <div className="mt-3 space-y-2">
        <input
          data-testid="mcp-template-search"
          className={resourceField}
          value={search}
          placeholder={t(
            I18nKey.RESOURCE$FILTER_BY_NAME_TRANSPORT_OR_CAPABILITY,
          )}
          onChange={(e) => setSearch(e.target.value)}
        />
        {templates
          .filter((t) =>
            `${t.name} ${t.transport} ${t.description}`
              .toLowerCase()
              .includes(search.toLowerCase()),
          )
          .map((t) => (
            <button
              key={t.name}
              type="button"
              className={styles.pickerItem}
              onClick={() =>
                apply({
                  ...EMPTY_MCP_FORM,
                  ...t.settings,
                  transport: t.transport,
                })
              }
            >
              <span className="flex items-center justify-between gap-2 text-sm">
                <strong>{t.name}</strong>
                <span className={styles.transport}>{t.transport}</span>
              </span>
              <small className="text-muted">{t.description}</small>
            </button>
          ))}
        <details>
          <summary>JSON</summary>
          <textarea
            data-testid="mcp-json"
            className={`${resourceField} font-mono`}
            value={text}
            placeholder={serverExample}
            onChange={(e) => {
              setText(e.target.value);
              setError(false);
            }}
          />
          <button
            type="button"
            className={resourceButton}
            data-testid="mcp-json-preview"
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
          </button>
          {error && (
            <p role="alert">
              {t(I18nKey.RESOURCE$ENTER_ONE_VALID_MCP_SERVER_DEFINITION)}
            </p>
          )}
        </details>
      </div>
    </details>
  );
}
