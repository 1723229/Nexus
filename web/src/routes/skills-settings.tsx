import styles from "#/components/features/skill-registry/skill-library.module.css";
import React from "react";
import { useTranslation } from "react-i18next";
import { HttpError } from "@nexus/client";
import { Ellipsis, Plus, Search, Upload } from "lucide-react";
import { Button, Dialog, DialogTrigger, Popover } from "react-aria-components";
import { useQueryClient } from "@tanstack/react-query";
import { SkillPackageImport } from "#/components/features/skill-registry/skill-package-import";
import {
  SkillBackButton,
  SkillIcon,
} from "#/components/features/skill-registry/skill-document";
import { BrandButton } from "#/components/features/settings/brand-button";
import {
  RegistryScopeFilter,
  type ScopeFilter,
} from "#/components/features/skills/registry-scope-filter";
import { TrySkillButton } from "#/components/features/skill-registry/try-skill-button";
import { SkillDetail } from "#/components/features/skill-registry/skill-detail";
import { SkillEditor } from "#/components/features/skill-registry/skill-editor";
import { useCurrentUser } from "#/hooks/query/use-current-user";
import {
  useRegistrySkills,
  useSkillRegistryMutations,
  useSkillVersion,
  SKILL_REGISTRY_QUERY_KEY,
} from "#/hooks/query/use-skill-registry";
import { I18nKey } from "#/i18n/declaration";
import SkillService, {
  type Skill,
  type SkillBinding,
} from "#/api/skill-registry/skill-registry.api";
import { displayErrorToast } from "#/utils/custom-toast-handlers";
import { extensionModuleEmptyStateClassName } from "#/utils/extension-module-card-classes";
import { settingsLikeMainScrollClassName } from "#/utils/settings-like-page-layout-classes";

function DraftEditor({
  skill,
  version,
  isAdmin,
  onClose,
}: {
  skill: Skill;
  version: number;
  isAdmin: boolean;
  onClose: () => void;
}) {
  const { t } = useTranslation("nexus");
  const request = useSkillVersion(skill.id, version);
  if (!request.data)
    return (
      <section>
        <SkillBackButton
          onClick={onClose}
          testId="skill-editor-close"
          label={skill.name}
        />
        {request.isError ? (
          <button type="button" onClick={() => void request.refetch()}>
            {t(I18nKey.LAUNCH$TRY_AGAIN)}
          </button>
        ) : (
          <p role="status">{t(I18nKey.HOME$LOADING)}</p>
        )}
      </section>
    );
  return (
    <SkillEditor
      editing={{ skill, draft: request.data }}
      canWriteGlobal={isAdmin}
      onClose={onClose}
    />
  );
}

type Page =
  | { kind: "directory" | "add" | "import" }
  | { kind: "detail"; id: number }
  | { kind: "draft"; id: number; version: number };

function SkillsSettingsScreen() {
  const { t } = useTranslation("nexus");
  const userRequest = useCurrentUser();
  const registry = useRegistrySkills();
  const { setEnabled } = useSkillRegistryMutations();
  const cache = useQueryClient();
  const [search, setSearch] = React.useState("");
  const [category, setCategory] = React.useState("");
  const [scope, setScope] = React.useState<ScopeFilter>("all");
  const [page, setPage] = React.useState<Page>({ kind: "directory" });
  const main = React.useRef<HTMLElement>(null);
  const previousDirectory = React.useRef<{
    scrollTop: number;
    buttonName: string;
  } | null>(null);
  const openFromDirectory = (next: Page, buttonName: string) => {
    previousDirectory.current = {
      scrollTop: main.current?.scrollTop ?? 0,
      buttonName,
    };
    setPage(next);
  };
  React.useLayoutEffect(() => {
    const previous = previousDirectory.current;
    if (page.kind !== "directory" || !previous || !main.current) return;
    main.current.scrollTop = previous.scrollTop;
    const target =
      main.current.querySelector<HTMLElement>(
        `button[name="${previous.buttonName}"]`,
      ) ?? main.current.querySelector<HTMLElement>("h1");
    target?.focus({ preventScroll: true });
    previousDirectory.current = null;
  }, [page.kind]);
  const user = userRequest.data;
  const skills = registry.data ?? [];
  const opened =
    "id" in page ? skills.find((s) => s.id === page.id) : undefined;
  const isAdmin = user?.is_superuser === true;
  const directory = () => setPage({ kind: "directory" });
  const fail = (error: unknown) =>
    displayErrorToast(
      (error instanceof HttpError ? error.detail : undefined) ??
        t(I18nKey.ERROR$GENERIC),
    );
  const changePersonal = async (action: Promise<unknown>) => {
    try {
      await action;
      await cache.invalidateQueries({ queryKey: SKILL_REGISTRY_QUERY_KEY });
    } catch (error) {
      fail(error);
    }
  };
  const toggle = (skill: Skill, binding: SkillBinding, enabled: boolean) => {
    if (binding.scope === "global" && !isAdmin) {
      const personal = skill.bindings.find((item) => item.scope === "user");
      void changePersonal(
        personal
          ? SkillService.setEnabled(personal.id, enabled)
          : SkillService.bindPersonal(skill.id, enabled),
      );
    } else
      setEnabled.mutate({ bindingId: binding.id, enabled }, { onError: fail });
  };
  const categories = Array.from(
    new Set(
      skills.flatMap((skill) =>
        skill.published?.category ? [skill.published.category] : [],
      ),
    ),
  );
  const visibleSkills = skills.flatMap((skill) => {
    const binding =
      scope === "all"
        ? (skill.bindings.find((b) => b.scope === "user") ??
          skill.bindings.find((b) => b.scope === "global"))
        : skill.bindings.find((b) => b.scope === scope);
    const haystack = [
      skill.name,
      skill.published?.description,
      skill.published?.category,
      ...(skill.published?.triggers ?? []),
    ]
      .join(" ")
      .toLowerCase();
    return binding &&
      (!category || skill.published?.category === category) &&
      haystack.includes(search.trim().toLowerCase())
      ? [{ skill, binding }]
      : [];
  });
  let content;
  if (registry.isError || userRequest.isError) {
    content = (
      <div role="alert">
        {t(I18nKey.ERROR$GENERIC)}{" "}
        <button
          type="button"
          onClick={() => {
            void registry.refetch();
            void userRequest.refetch();
          }}
        >
          {t(I18nKey.LAUNCH$TRY_AGAIN)}
        </button>
      </div>
    );
  } else if (registry.isLoading || userRequest.isLoading) {
    content = (
      <p role="status" className="text-sm text-text-secondary">
        {t(I18nKey.HOME$LOADING)}
      </p>
    );
  } else if (page.kind === "add") {
    content = <SkillEditor canWriteGlobal={isAdmin} onClose={directory} />;
  } else if (page.kind === "import") {
    content = <SkillPackageImport admin={isAdmin} onClose={directory} />;
  } else if (page.kind === "draft" && opened) {
    content = (
      <DraftEditor
        skill={opened}
        version={page.version}
        isAdmin={isAdmin}
        onClose={() => setPage({ kind: "detail", id: opened.id })}
      />
    );
  } else if (page.kind === "detail" && opened) {
    content = (
      <SkillDetail
        key={opened.id}
        skill={opened}
        author={
          opened.created_by === user?.id
            ? user.username
            : `#${opened.created_by}`
        }
        canChange={isAdmin || opened.created_by === user?.id}
        onEditDraft={(draft) =>
          setPage({ kind: "draft", id: opened.id, version: draft.version })
        }
        onClose={directory}
        onInherit={(binding) =>
          void changePersonal(SkillService.inherit(binding.id))
        }
      />
    );
  } else {
    content = (
      <div className="min-w-0">
        <header className="mb-4.5 flex flex-wrap items-center justify-between gap-3">
          <h1 tabIndex={-1} className="text-xl font-semibold tracking-tight">
            {t(I18nKey.SKILLREG$TITLE)}
          </h1>
          <div className="flex flex-wrap gap-2">
            <BrandButton
              type="button"
              variant="secondary"
              name="skill-import"
              testId="skill-import"
              startContent={<Upload size={15} />}
              onClick={() =>
                openFromDirectory({ kind: "import" }, "skill-import")
              }
            >
              {t(I18nKey.RESOURCE$IMPORT_SKILL)}
            </BrandButton>
            <BrandButton
              type="button"
              variant="primary"
              name="skill-add"
              testId="skill-add"
              startContent={<Plus size={15} />}
              onClick={() => openFromDirectory({ kind: "add" }, "skill-add")}
            >
              {t(I18nKey.SKILLREG$ADD)}
            </BrandButton>
          </div>
        </header>
        <div className="mb-4.5 grid gap-3">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <RegistryScopeFilter value={scope} onChange={setScope} />
            <label className="flex h-9 w-full items-center gap-2 rounded-lg border border-border bg-surface px-3 text-text-secondary focus-within:outline-2 focus-within:outline-primary sm:max-w-80">
              <Search size={16} aria-hidden />
              <input
                data-testid="skill-search"
                type="search"
                className="min-w-0 flex-1 bg-transparent text-sm text-foreground outline-none"
                aria-label={t(I18nKey.RESOURCE$SEARCH_SKILLS)}
                placeholder={t(I18nKey.RESOURCE$SEARCH_SKILLS)}
                value={search}
                onChange={(event) => setSearch(event.target.value)}
              />
            </label>
          </div>
          {categories.length > 0 && (
            <div
              role="group"
              aria-label={t(I18nKey.RESOURCE$CATEGORY)}
              data-testid="skill-category-filter"
              className={`${styles.categories} flex flex-wrap gap-2`}
            >
              {["", ...categories].map((item) => (
                <button
                  type="button"
                  key={item}
                  aria-pressed={category === item}
                  onClick={() => setCategory(item)}
                >
                  {item || t(I18nKey.RESOURCE$ALL_CATEGORIES)}
                </button>
              ))}
            </div>
          )}
        </div>
        {!visibleSkills.length ? (
          <div
            data-testid="skills-empty"
            className={extensionModuleEmptyStateClassName}
          >
            <p className="text-sm">
              {t(
                skills.length
                  ? I18nKey.COMMON$NO_RESULTS
                  : I18nKey.SKILLREG$EMPTY,
              )}
            </p>
          </div>
        ) : (
          <div className="@container">
            <div className="grid min-w-0 gap-3 @min-[640px]:grid-cols-2">
              {visibleSkills.map(({ skill, binding }) => {
                const personal = skill.bindings.find(
                  (item) => item.scope === "user",
                );
                const enabled =
                  !isAdmin && personal ? personal.enabled : binding.enabled;
                return (
                  <article
                    key={skill.id}
                    data-testid="skill-item"
                    data-skill-id={skill.id}
                    className={`${styles.card} relative flex min-w-0 items-center gap-3.5 rounded-xl border border-border p-3.5`}
                  >
                    <button
                      type="button"
                      name={`skill-open-${skill.id}`}
                      data-testid={`skill-open-${skill.id}`}
                      aria-label={skill.name}
                      onClick={() =>
                        openFromDirectory(
                          { kind: "detail", id: skill.id },
                          `skill-open-${skill.id}`,
                        )
                      }
                      className="flex min-w-0 flex-1 self-start items-start gap-3.5 text-left after:absolute after:inset-0 after:rounded-xl focus-visible:outline-offset-2"
                    >
                      <SkillIcon name={skill.name} />
                      <span className="grid min-w-0 flex-1 gap-0.5">
                        <strong
                          className="truncate text-sm font-semibold"
                          title={skill.name}
                        >
                          {skill.name}
                        </strong>
                        {skill.published?.description && (
                          <span
                            className="truncate text-xs-plus leading-4 text-text-secondary"
                            title={skill.published.description}
                          >
                            {skill.published.description}
                          </span>
                        )}
                      </span>
                    </button>
                    <div className="relative flex shrink-0 items-center gap-2">
                      {skill.published && (
                        <TrySkillButton
                          skill={skill}
                          version={skill.published}
                          testId={`skill-card-try-${skill.id}`}
                        />
                      )}
                      <DialogTrigger>
                        <Button
                          data-testid={`skill-more-${skill.id}`}
                          aria-label={`${t(I18nKey.COMMON$MORE_OPTIONS)} · ${skill.name}`}
                          className="grid size-7 place-items-center rounded-lg text-text-secondary hover:bg-interactive-hover"
                        >
                          <Ellipsis size={17} aria-hidden />
                        </Button>
                        <Popover
                          placement="bottom end"
                          className="z-50 min-w-44 rounded-lg border border-border bg-surface p-3 text-foreground shadow-md"
                        >
                          <Dialog
                            aria-label={skill.name}
                            className="grid gap-2 outline-none"
                          >
                            <span className="block text-xs text-text-secondary">
                              <span data-testid={`skill-scope-${skill.id}`}>
                                {t(
                                  binding.scope === "global"
                                    ? I18nKey.MCP$SCOPE_BADGE_GLOBAL
                                    : I18nKey.MCP$SCOPE_BADGE_USER,
                                )}
                              </span>
                              {" · "}
                              <span
                                data-testid={`skill-version-label-${skill.id}`}
                              >
                                {skill.published
                                  ? t(I18nKey.SKILLREG$VERSION, {
                                      version: skill.published.version,
                                    })
                                  : t(I18nKey.SKILLREG$NOT_PUBLISHED)}
                              </span>
                              {skill.has_draft &&
                                ` · ${t(I18nKey.SKILLREG$HAS_DRAFT)}`}
                            </span>
                            <button
                              type="button"
                              role="switch"
                              aria-checked={enabled}
                              data-testid={`skill-toggle-${skill.id}`}
                              onClick={() => toggle(skill, binding, !enabled)}
                              className="flex items-center justify-between gap-3 border-t border-border pt-2 text-sm"
                            >
                              {t(I18nKey.COMMON$ENABLE)}
                              <span
                                aria-hidden
                                className={`flex h-4 w-7 items-center rounded-full p-0.5 ${enabled ? "justify-end bg-contrast" : "bg-text-dim"}`}
                              >
                                <span className="size-3 rounded-full bg-canvas-base" />
                              </span>
                            </button>
                          </Dialog>
                        </Popover>
                      </DialogTrigger>
                    </div>
                  </article>
                );
              })}
            </div>
          </div>
        )}
      </div>
    );
  }
  return (
    <div
      data-testid="skills-settings-screen"
      className="flex h-full min-w-0 flex-col gap-2 lg:px-6"
    >
      <main
        ref={main}
        key={page.kind}
        className={settingsLikeMainScrollClassName}
      >
        <div className="mx-auto grid w-full max-w-400 min-w-0 gap-4">
          {content}
        </div>
      </main>
    </div>
  );
}

export default SkillsSettingsScreen;
