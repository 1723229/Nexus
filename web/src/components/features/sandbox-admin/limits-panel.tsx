import React from "react";
import { useTranslation } from "react-i18next";
import { BrandButton } from "#/components/features/settings/brand-button";
import { SettingsInput } from "#/components/features/settings/settings-input";
import { QueryFeedback } from "#/components/shared/query-feedback";
import { I18nKey } from "#/i18n/declaration";
import {
  useSandboxQuota,
  useSandboxQuotaMutations,
} from "#/hooks/query/use-sandbox-admin";
import type {
  PlatformQuota,
  QuotaRow,
  UserQuota,
} from "#/api/sandbox-admin-service/sandbox-admin-service.api";
import { displayApiErrorToast } from "#/utils/custom-toast-handlers";
import { cn } from "#/utils/utils";

type Draft = Record<string, string>;

const PLATFORM_FIELDS = [
  { name: "max_live", label: I18nKey.SBOXADM$MAX_LIVE, required: true },
  { name: "max_per_user", label: I18nKey.SBOXADM$MAX_PER_USER, required: true },
  { name: "idle_minutes", label: I18nKey.SBOXADM$IDLE, required: true },
  { name: "retain_days", label: I18nKey.SBOXADM$RETAIN, required: true },
  {
    name: "planning_memory_mib",
    label: I18nKey.SBOXADM$PLANNING_MEMORY,
    required: true,
    min: 1,
  },
  {
    name: "reserve_percent",
    label: I18nKey.SBOXADM$RESERVE_PERCENT,
    required: true,
    min: 0,
    max: 99,
  },
  { name: "memory_mib", label: I18nKey.SBOXADM$MEMORY, required: false },
  { name: "cpu_millicores", label: I18nKey.SBOXADM$CPU, required: false },
  { name: "pids_limit", label: I18nKey.SBOXADM$PIDS, required: false },
] as const;

const USER_FIELDS = [
  { name: "max_per_user", label: I18nKey.SBOXADM$MAX_PER_USER },
  { name: "memory_mib", label: I18nKey.SBOXADM$MEMORY },
  { name: "cpu_millicores", label: I18nKey.SBOXADM$CPU },
  { name: "pids_limit", label: I18nKey.SBOXADM$PIDS },
] as const;

const draftOf = (
  row: QuotaRow | undefined,
  names: readonly (keyof PlatformQuota)[],
): Draft =>
  Object.fromEntries(names.map((name) => [name, String(row?.[name] ?? "")]));

/** A whole number, or null for an empty box; NaN for anything else, which the form refuses. */
const number = (text: string): number | null =>
  text.trim() === "" ? null : /^\d+$/.test(text.trim()) ? Number(text) : NaN;

function PlatformForm({ platform }: { platform: QuotaRow }) {
  const { t } = useTranslation("nexus");
  const { setPlatform } = useSandboxQuotaMutations();
  const [draft, setDraft] = React.useState<Draft>(() =>
    draftOf(
      platform,
      PLATFORM_FIELDS.map((field) => field.name),
    ),
  );
  const parsed = Object.fromEntries(
    PLATFORM_FIELDS.map((field) => [field.name, number(draft[field.name])]),
  );
  const valid = PLATFORM_FIELDS.every((field) => {
    const value = parsed[field.name];
    if (value === null) return !field.required;
    return (
      Number.isSafeInteger(value) &&
      (!("min" in field) || value >= field.min) &&
      (!("max" in field) || value <= field.max)
    );
  });

  return (
    <form
      data-testid="sandbox-limits-form"
      className="flex flex-col gap-4"
      onSubmit={(event) => {
        event.preventDefault();
        if (!valid || setPlatform.isPending) return;
        setPlatform.mutate(parsed as unknown as PlatformQuota, {
          onError: (error) =>
            displayApiErrorToast(error, t(I18nKey.ERROR$GENERIC)),
        });
      }}
    >
      <div className="grid gap-4 sm:grid-cols-2">
        {PLATFORM_FIELDS.map((field) => (
          <SettingsInput
            key={field.name}
            testId={`sandbox-limit-${field.name}`}
            label={t(field.label)}
            type="number"
            min={"min" in field ? field.min : 0}
            max={"max" in field ? field.max : undefined}
            value={draft[field.name]}
            placeholder={
              field.required ? undefined : t(I18nKey.SBOXADM$CEILING_HINT)
            }
            onChange={(value) => {
              setPlatform.reset();
              setDraft((current) => ({ ...current, [field.name]: value }));
            }}
          />
        ))}
      </div>
      <div className="flex items-center gap-3">
        <BrandButton
          type="submit"
          variant="primary"
          testId="sandbox-limits-save"
          isDisabled={!valid || setPlatform.isPending}
        >
          {t(I18nKey.SBOXADM$SAVE)}
        </BrandButton>
        {setPlatform.isSuccess ? (
          <span
            role="status"
            data-testid="sandbox-limits-saved"
            className="text-xs text-tertiary-light"
          >
            {t(I18nKey.SBOXADM$SAVED)}
          </span>
        ) : null}
      </div>
    </form>
  );
}

function UserLimits({ users }: { users: QuotaRow[] }) {
  const { t } = useTranslation("nexus");
  const { setUser, removeUser } = useSandboxQuotaMutations();
  const [userId, setUserId] = React.useState("");
  const [draft, setDraft] = React.useState<Draft>(() =>
    draftOf(
      undefined,
      USER_FIELDS.map((field) => field.name),
    ),
  );
  const id = number(userId);
  const quota: UserQuota = {
    max_per_user: number(draft.max_per_user),
    memory_mib: number(draft.memory_mib),
    cpu_millicores: number(draft.cpu_millicores),
    pids_limit: number(draft.pids_limit),
  };
  const valid =
    id !== null &&
    Number.isSafeInteger(id) &&
    id > 0 &&
    Object.values(quota).every(
      (value) => value === null || Number.isSafeInteger(value),
    );
  const fail = (error: unknown) =>
    displayApiErrorToast(error, t(I18nKey.ERROR$GENERIC));

  return (
    <section data-testid="sandbox-user-limits" className="flex flex-col gap-4">
      <h3 className="text-sm font-semibold">
        {t(I18nKey.SBOXADM$USERS_TITLE)}
      </h3>
      <p className="text-xs text-tertiary-light">
        {t(I18nKey.SBOXADM$USERS_HINT)}
      </p>
      {users.length === 0 ? (
        <p data-testid="sandbox-users-empty" className="text-sm text-contrast">
          {t(I18nKey.SBOXADM$USERS_EMPTY)}
        </p>
      ) : (
        <ul className="flex flex-col gap-2">
          {users.map((row) => (
            <li
              key={row.user_id}
              data-testid="sandbox-user-limit"
              data-user-id={row.user_id}
              className="flex flex-wrap items-center justify-between gap-2 text-xs"
            >
              <span>
                #{row.user_id} ·{" "}
                {USER_FIELDS.map(
                  (field) => `${field.name}=${row[field.name] ?? "—"}`,
                ).join(" · ")}
              </span>
              <span className="flex gap-2">
                <BrandButton
                  type="button"
                  variant="secondary"
                  testId="sandbox-user-edit"
                  onClick={() => {
                    setUserId(String(row.user_id));
                    setDraft(
                      draftOf(
                        row,
                        USER_FIELDS.map((field) => field.name),
                      ),
                    );
                  }}
                >
                  {t(I18nKey.SBOX$EDIT)}
                </BrandButton>
                <BrandButton
                  type="button"
                  variant="danger"
                  testId="sandbox-user-remove"
                  isDisabled={removeUser.isPending}
                  onClick={() =>
                    removeUser.mutate(row.user_id as number, { onError: fail })
                  }
                >
                  {t(I18nKey.SBOXADM$USER_REMOVE)}
                </BrandButton>
              </span>
            </li>
          ))}
        </ul>
      )}
      <form
        data-testid="sandbox-user-form"
        className={cn("grid gap-4 sm:grid-cols-2")}
        onSubmit={(event) => {
          event.preventDefault();
          if (!valid || id === null || setUser.isPending) return;
          setUser.mutate({ userId: id, quota }, { onError: fail });
        }}
      >
        <SettingsInput
          testId="sandbox-user-id"
          label={t(I18nKey.SBOXADM$USER_ID)}
          type="number"
          min={1}
          value={userId}
          onChange={setUserId}
        />
        {USER_FIELDS.map((field) => (
          <SettingsInput
            key={field.name}
            testId={`sandbox-user-${field.name}`}
            label={t(field.label)}
            type="number"
            min={0}
            value={draft[field.name]}
            showOptionalTag
            onChange={(value) =>
              setDraft((current) => ({ ...current, [field.name]: value }))
            }
          />
        ))}
        <div>
          <BrandButton
            type="submit"
            variant="primary"
            testId="sandbox-user-save"
            isDisabled={!valid || setUser.isPending}
          >
            {t(I18nKey.SBOXADM$USER_SET)}
          </BrandButton>
        </div>
      </form>
    </section>
  );
}

/** The platform's sandbox limits, and the limits some users have of their own. */
export function LimitsPanel() {
  const { data, isError, refetch } = useSandboxQuota();
  if (!data) {
    return (
      <QueryFeedback onRetry={isError ? () => void refetch() : undefined} />
    );
  }

  return (
    <div data-testid="sandbox-limits" className="flex flex-col gap-8">
      <PlatformForm platform={data.platform} />
      <UserLimits users={data.users} />
    </div>
  );
}
