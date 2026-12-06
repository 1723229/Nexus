import { I18nKey } from "#/i18n/declaration";
import { useTranslation } from "react-i18next";
import React from "react";
import { useNavigation } from "#/context/navigation-context";
import { useResourceChoices } from "#/stores/resource-choices";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Service, { type McpServer } from "#/api/mcp-registry/mcp-registry.api";
import {
  resourceButton,
  resourceField,
} from "#/components/features/skills/resource-controls";

export function McpCredentials({ server }: { server: McpServer }) {
  const { t, i18n } = useTranslation("nexus");
  const durationFormat = new Intl.NumberFormat(i18n.language, {
    style: "unit",
    unit: "millisecond",
    unitDisplay: "narrow",
  });
  const cache = useQueryClient();
  const { navigate } = useNavigation();
  const [version, setVersion] = React.useState(server.version_id!);
  const revisions = useQuery({
    queryKey: ["mcp-versions", server.id],
    queryFn: () => Service.versions(server.id),
  });
  const historical = revisions.data?.find((row) => row.id === version);
  const usesOAuth = historical ? !!historical.config.oauth : !!server.oauth;
  const key = ["mcp-auth", server.id, version];
  const state = useQuery({
    queryKey: key,
    queryFn: () => Service.authorization(server.id, version),
  });
  const [keyName, setKeyName] = React.useState(
    server.transport === "stdio" ? "" : "Authorization",
  );
  const [value, setValue] = React.useState("");
  const action = useMutation({
    mutationFn: async (
      kind: "stage" | "activate" | "connect" | "disconnect",
    ) => {
      if (kind === "stage") {
        await Service.stage(server.id, version, {
          [server.transport === "stdio" ? "env" : "headers"]: {
            [keyName]: value,
          },
        });
        setValue("");
      } else if (kind === "activate")
        await Service.activate(server.id, version);
      else if (kind === "disconnect") await Service.revoke(server.id, version);
      else {
        const start = await Service.connect(server.id, version);
        window.location.assign(start.authorization_url);
      }
    },
    onSettled: () => cache.invalidateQueries({ queryKey: key }),
  });
  const labels = {
    disconnected: t(I18nKey.CHAT_INTERFACE$DISCONNECTED),
    configured: t(I18nKey.RESOURCE$CONFIGURED),
    authorizing: t(I18nKey.RESOURCE$AUTHORIZING),
    connected: t(I18nKey.RESOURCE$CONNECTED),
    expired: t(I18nKey.RESOURCE$EXPIRED),
    revoked: t(I18nKey.RESOURCE$REVOKED),
  };
  return (
    <details
      data-testid="mcp-credentials"
      className="rounded-lg border border-border p-3"
    >
      <summary>
        {t(I18nKey.RESOURCE$MY_AUTHORIZATION)} ·{" "}
        {state.data ? labels[state.data.state] : "…"}
      </summary>
      <div className="mt-3 space-y-2">
        {revisions.data && (
          <label>
            {t(I18nKey.SKILLREG$VERSIONS)}
            <select
              data-testid="mcp-auth-version"
              className={resourceField}
              value={version}
              onChange={(e) => {
                setVersion(Number(e.target.value));
                setValue("");
              }}
            >
              {revisions.data.map((row) => (
                <option value={row.id} key={row.id}>
                  {t(I18nKey.SKILLREG$VERSION, { version: row.version })}
                </option>
              ))}
            </select>
          </label>
        )}
        <button
          type="button"
          className={resourceButton}
          data-testid="mcp-try-once"
          onClick={() => {
            useResourceChoices.getState().add({
              kind: "mcp",
              resource_id: server.id,
              version_id: version,
              name: server.name,
            });
            navigate("/conversations");
          }}
        >
          {t(I18nKey.RESOURCE$TRY_IN_A_NEW_CHAT)}
        </button>
        {historical && (
          <pre
            data-testid="mcp-version-config"
            className="whitespace-pre-wrap text-xs"
          >
            {JSON.stringify(historical.config, null, 2)}
          </pre>
        )}
        {state.data?.discovery && (
          <p data-testid="mcp-discovery-evidence" className="text-sm">
            {t(I18nKey.RESOURCE$TOOL_DISCOVERY)} ·{" "}
            {state.data.discovery.ok
              ? `${state.data.discovery.tools.length} ${t(I18nKey.RESOURCE$TOOLS)}`
              : state.data.discovery.error_kind}{" "}
            · {durationFormat.format(state.data.discovery.duration_ms)} ·{" "}
            {new Date(state.data.discovery.checked_at).toLocaleString()}{" "}
            {state.data.discovery.image}
          </p>
        )}
        {usesOAuth ? (
          <button
            type="button"
            className={resourceButton}
            disabled={action.isPending}
            onClick={() => action.mutate("connect")}
          >
            {t(I18nKey.RESOURCE$CONNECT_WITH_OAUTH)}
          </button>
        ) : (
          <>
            <label>
              {t(I18nKey.RESOURCE$CREDENTIAL_NAME)}
              <input
                className={resourceField}
                value={keyName}
                onChange={(e) => setKeyName(e.target.value)}
              />
            </label>
            <label>
              {t(I18nKey.RESOURCE$CREDENTIAL_VALUE)}
              <input
                className={resourceField}
                type="password"
                autoComplete="new-password"
                value={value}
                onChange={(e) => setValue(e.target.value)}
              />
            </label>
            <button
              type="button"
              data-testid="mcp-stage"
              className={resourceButton}
              disabled={!value || !keyName || action.isPending}
              onClick={() => action.mutate("stage")}
            >
              {t(I18nKey.RESOURCE$STAGE_CREDENTIAL)}
            </button>
            {state.data?.has_staged && (
              <button
                data-testid="mcp-activate-credential"
                type="button"
                className={resourceButton}
                disabled={action.isPending}
                onClick={() => action.mutate("activate")}
              >
                {t(I18nKey.RESOURCE$ACTIVATE_STAGED_CREDENTIAL)}
              </button>
            )}
          </>
        )}
        {state.data &&
          (state.data.state !== "revoked" || state.data.retry_revocation) && (
            <button
              type="button"
              className={resourceButton}
              disabled={action.isPending}
              onClick={() => action.mutate("disconnect")}
            >
              {t(I18nKey.RESOURCE$DISCONNECT_FOR_MY_ACCOUNT)}
            </button>
          )}
        {(action.isError || state.isError) && (
          <p role="alert">
            {t(I18nKey.RESOURCE$COULD_NOT_UPDATE_OR_READ_AUTHORIZATION)}
          </p>
        )}
      </div>
    </details>
  );
}
