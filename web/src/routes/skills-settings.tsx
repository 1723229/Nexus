import React from "react";
import { useTranslation } from "react-i18next";
import { HttpError } from "@nexus/client";
import { Puzzle } from "lucide-react";
import { BrandButton } from "#/components/features/settings/brand-button";
import {
  ExtensionsNavigation,
  ExtensionsCompactNavigation,
} from "#/components/features/skills/extensions-navigation";
import {
  RegistryScopeFilter,
  type ScopeFilter,
} from "#/components/features/skills/registry-scope-filter";
import { SkillDetail } from "#/components/features/skill-registry/skill-detail";
import { SkillEditor } from "#/components/features/skill-registry/skill-editor";
import { CirclePlusCheckToggle } from "#/components/shared/buttons/circle-plus-check-toggle";
import { useCurrentUser } from "#/hooks/query/use-current-user";
import {
  useRegistrySkills,
  useSkillRegistryMutations,
  useSkillVersion,
} from "#/hooks/query/use-skill-registry";
import { I18nKey } from "#/i18n/declaration";
import type {
  Skill,
  SkillBinding,
  SkillVersion,
} from "#/api/skill-registry/skill-registry.api";
import { displayErrorToast } from "#/utils/custom-toast-handlers";
import {
  extensionModuleCardGridClassName,
  extensionModuleCardInteractiveClassName,
  extensionModuleCardSurfaceClassName,
  extensionModuleEmptyStateClassName,
} from "#/utils/extension-module-card-classes";
import { settingsLikeMainScrollClassName } from "#/utils/settings-like-page-layout-classes";
import { cn } from "#/utils/utils";

/** Loads a draft's text, then opens the editor on it. */
function DraftEditor({
  skill,
  draft,
  isAdmin,
  onClose,
}: {
  skill: Skill;
  draft: SkillVersion;
  isAdmin: boolean;
  onClose: () => void;
}) {
  const { data } = useSkillVersion(skill.id, draft.version);
  if (!data) return null;
  return (
    <SkillEditor
      editing={{ skill, draft: data }}
      canWriteGlobal={isAdmin}
      onClose={onClose}
    />
  );
}

function SkillsSettingsScreen() {
  const { t } = useTranslation("nexus");
  const { data: user, isLoading: userLoading } = useCurrentUser();
  const { data: skills, isLoading } = useRegistrySkills();
  const { setEnabled } = useSkillRegistryMutations();
  const [adding, setAdding] = React.useState(false);
  const [opened, setOpened] = React.useState<Skill | null>(null);
  const [drafting, setDrafting] = React.useState<{
    skill: Skill;
    draft: SkillVersion;
  } | null>(null);

  const [scope, setScope] = React.useState<ScopeFilter>("all");
  const isAdmin = user?.is_superuser === true;

  const toggle = (binding: SkillBinding, enabled: boolean) =>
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
      data-testid="skills-settings-screen"
      className="flex h-full gap-4 lg:gap-10 lg:pl-10"
    >
      <ExtensionsNavigation />
      {children}
    </div>
  );

  if (isLoading || userLoading || !skills) {
    return shell(
      <div className="flex h-full flex-1 items-center justify-center px-4 lg:px-0">
        <div className="h-8 w-8 animate-spin rounded-full border-2 border-transparent border-t-contrast" />
      </div>,
    );
  }

  const visibleScope = scope === "all" ? "user" : scope;
  const visibleSkills = skills.flatMap((skill) => {
    const binding =
      skill.bindings.find((item) => item.scope === visibleScope) ??
      (scope === "all"
        ? skill.bindings.find((item) => item.scope === "global")
        : undefined);
    return binding ? [{ skill, binding }] : [];
  });

  return shell(
    <main className={settingsLikeMainScrollClassName}>
      <div className="mx-auto flex w-full min-w-0 max-w-200 flex-col gap-6">
        <ExtensionsCompactNavigation />
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="min-w-0 flex-1 basis-64 space-y-1">
            <h2 className="text-xl font-medium leading-6 text-foreground">
              {t(I18nKey.SKILLREG$TITLE)}
            </h2>
            <div className="max-w-2xl text-sm text-tertiary-light">
              {t(I18nKey.SKILLREG$DESCRIPTION)}
            </div>
          </div>
          <BrandButton
            type="button"
            variant="secondary"
            testId="skill-add"
            className="flex-shrink-0 whitespace-nowrap"
            onClick={() => setAdding(true)}
          >
            {t(I18nKey.SKILLREG$ADD)}
          </BrandButton>
        </div>

        <RegistryScopeFilter value={scope} onChange={setScope} />
        {visibleSkills.length === 0 ? (
          <div
            data-testid="skills-empty"
            className={extensionModuleEmptyStateClassName}
          >
            <p className="text-sm text-contrast">
              {t(
                scope === "all"
                  ? I18nKey.SKILLREG$EMPTY
                  : I18nKey.COMMON$NO_RESULTS,
              )}
            </p>
          </div>
        ) : (
          <div className={extensionModuleCardGridClassName}>
            {visibleSkills.map(({ skill, binding }) => {
              const canSwitch = binding.scope === "user" || isAdmin;
              return (
                <div
                  key={`${skill.id}-${binding.id}`}
                  data-testid="skill-item"
                  data-skill-id={skill.id}
                  role="button"
                  tabIndex={0}
                  onClick={() => setOpened(skill)}
                  onKeyDown={(event) => {
                    if (event.key === "Enter" || event.key === " ") {
                      event.preventDefault();
                      setOpened(skill);
                    }
                  }}
                  className={cn(
                    "flex min-h-33 flex-col gap-2 overflow-hidden p-4 text-left",
                    extensionModuleCardSurfaceClassName,
                    extensionModuleCardInteractiveClassName,
                  )}
                >
                  <header className="flex items-start justify-between gap-3">
                    <div className="flex min-w-0 items-center gap-2">
                      <Puzzle className="h-4 w-4 shrink-0" aria-hidden />
                      <h3
                        className="truncate text-sm font-semibold"
                        title={skill.name}
                      >
                        {skill.name}
                      </h3>
                    </div>
                    {canSwitch ? (
                      <div
                        onClick={(event) => event.stopPropagation()}
                        onKeyDown={(event) => event.stopPropagation()}
                      >
                        <CirclePlusCheckToggle
                          testId={`skill-toggle-${skill.id}`}
                          isSelected={binding.enabled}
                          onToggle={(enabled) => toggle(binding, enabled)}
                          disableTooltipKey={I18nKey.COMMON$DISABLE}
                        />
                      </div>
                    ) : null}
                  </header>
                  <p className="text-xs text-tertiary-alt">
                    <span data-testid={`skill-scope-${skill.id}`}>
                      {binding.scope === "global"
                        ? t(I18nKey.MCP$SCOPE_BADGE_GLOBAL)
                        : t(I18nKey.MCP$SCOPE_BADGE_USER)}
                    </span>
                    {" · "}
                    <span data-testid={`skill-version-label-${skill.id}`}>
                      {skill.published
                        ? t(I18nKey.SKILLREG$VERSION, {
                            version: skill.published.version,
                          })
                        : t(I18nKey.SKILLREG$NOT_PUBLISHED)}
                    </span>
                    {skill.has_draft
                      ? ` · ${t(I18nKey.SKILLREG$HAS_DRAFT)}`
                      : ""}
                  </p>
                  {skill.published?.description ? (
                    <p className="line-clamp-2 text-xs text-tertiary-alt">
                      {skill.published.description}
                    </p>
                  ) : null}
                </div>
              );
            })}
          </div>
        )}
      </div>

      {adding ? (
        <SkillEditor
          canWriteGlobal={isAdmin}
          onClose={() => setAdding(false)}
        />
      ) : null}
      {opened ? (
        <SkillDetail
          skill={skills.find((skill) => skill.id === opened.id) ?? opened}
          canChange={isAdmin || opened.created_by === user?.id}
          onEditDraft={(draft) => {
            setDrafting({ skill: opened, draft });
            setOpened(null);
          }}
          onClose={() => setOpened(null)}
        />
      ) : null}
      {drafting ? (
        <DraftEditor
          skill={drafting.skill}
          draft={drafting.draft}
          isAdmin={isAdmin}
          onClose={() => setDrafting(null)}
        />
      ) : null}
    </main>,
  );
}

export default SkillsSettingsScreen;
