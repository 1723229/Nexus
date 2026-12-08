import { I18nKey } from "#/i18n/declaration";
import { useTranslation } from "react-i18next";
import React from "react";
import { ChevronDown, KeyRound } from "lucide-react";
import formStyles from "#/components/features/skills/resource-form.module.css";
import { useNavigation } from "#/context/navigation-context";
import { useResourceChoices } from "#/stores/resource-choices";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Service, { type McpServer } from "#/api/mcp-registry/mcp-registry.api";
import { resourceField } from "#/components/features/skills/resource-controls";
import { BrandButton } from "#/components/features/settings/brand-button";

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
    <details data-testid="mcp-credentials" className={formStyles.disclosure}>
      <summary>
        <KeyRound size={15} aria-hidden />
        <span>{t(I18nKey.RESOURCE$MY_AUTHORIZATION)}</span>
        <span
          role="status"
          className="rounded-full bg-surface-raised px-2 py-0.5 text-xs font-medium text-muted"
        >
          {state.data ? labels[state.data.state] : "…"}
        </span>
        <ChevronDown size={15} aria-hidden />
      </summary>
      <div className="grid min-w-0 gap-3 p-3">
        <div className="flex flex-wrap items-end justify-between gap-3">
          {revisions.data && (
            <label className="grid min-w-32 gap-2 text-sm">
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
          <BrandButton
            type="button"
            variant="secondary"
            testId="mcp-try-once"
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
          </BrandButton>
        </div>
        {historical && (
          <pre
            data-testid="mcp-version-config"
            className="max-h-40 overflow-auto rounded-lg border border-border bg-surface p-3 text-xs wrap-anywhere whitespace-pre-wrap"
          >
            {JSON.stringify(historical.config, null, 2)}
          </pre>
        )}
        {state.data?.discovery && (
          <p
            data-testid="mcp-discovery-evidence"
            className="rounded-lg border border-border bg-surface px-3 py-2 text-xs wrap-anywhere text-text-secondary"
          >
            {t(I18nKey.RESOURCE$TOOL_DISCOVERY)} ·{" "}
            {state.data.discovery.ok
              ? `${state.data.discovery.tools.length} ${t(I18nKey.RESOURCE$TOOLS)}`
              : state.data.discovery.error_kind}{" "}
            · {durationFormat.format(state.data.discovery.duration_ms)} ·{" "}
            {new Date(state.data.discovery.checked_at).toLocaleString()}{" "}
            {state.data.discovery.image}
          </p>
        )}
        {!usesOAuth && (
          <div className="grid min-w-0 gap-3 sm:grid-cols-2">
            <label className="grid gap-2 text-sm">
              {t(I18nKey.RESOURCE$CREDENTIAL_NAME)}
              <input
                className={resourceField}
                value={keyName}
                onChange={(e) => setKeyName(e.target.value)}
              />
            </label>
            <label className="grid gap-2 text-sm">
              {t(I18nKey.RESOURCE$CREDENTIAL_VALUE)}
              <input
                className={resourceField}
                type="password"
                autoComplete="new-password"
                value={value}
                onChange={(e) => setValue(e.target.value)}
              />
            </label>
          </div>
        )}
        <div className="flex flex-wrap gap-2">
          {usesOAuth ? (
            <BrandButton
              type="button"
              variant="primary"
              isDisabled={action.isPending}
              onClick={() => action.mutate("connect")}
            >
              {t(I18nKey.RESOURCE$CONNECT_WITH_OAUTH)}
            </BrandButton>
          ) : (
            <>
              <BrandButton
                type="button"
                testId="mcp-stage"
                variant="secondary"
                isDisabled={!value || !keyName || action.isPending}
                onClick={() => action.mutate("stage")}
              >
                {t(I18nKey.RESOURCE$STAGE_CREDENTIAL)}
              </BrandButton>
              {state.data?.has_staged && (
                <BrandButton
                  testId="mcp-activate-credential"
                  type="button"
                  variant="primary"
                  isDisabled={action.isPending}
                  onClick={() => action.mutate("activate")}
                >
                  {t(I18nKey.RESOURCE$ACTIVATE_STAGED_CREDENTIAL)}
                </BrandButton>
              )}
            </>
          )}
          {state.data &&
            (state.data.state !== "revoked" || state.data.retry_revocation) && (
              <BrandButton
                type="button"
                variant="secondary"
                isDisabled={action.isPending}
                onClick={() => action.mutate("disconnect")}
              >
                {t(I18nKey.RESOURCE$DISCONNECT_FOR_MY_ACCOUNT)}
              </BrandButton>
            )}
        </div>
        {(action.isError || state.isError) && (
          <p role="alert" className="text-sm text-feedback-error">
            {t(I18nKey.RESOURCE$COULD_NOT_UPDATE_OR_READ_AUTHORIZATION)}
          </p>
        )}
      </div>
    </details>
  );
}
