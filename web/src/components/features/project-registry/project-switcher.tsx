import { useEffect, useState } from "react";
import { Check, ChevronsUpDown, Folder, Layers2, Search } from "lucide-react";
import {
  Button,
  Dialog,
  DialogTrigger,
  ListBox,
  ListBoxItem,
  Popover,
} from "react-aria-components";
import { useTranslation } from "react-i18next";
import { I18nKey } from "#/i18n/declaration";
import { useRegistryProjects } from "#/hooks/query/use-project-registry";
import { useConversationProjectFilter } from "#/stores/conversation-project-filter-store";
import { cn } from "#/utils/utils";

export function ProjectSwitcher({
  collapsed,
  onSelect,
}: {
  collapsed: boolean;
  onSelect: (projectId: number | null) => void;
}) {
  const { t } = useTranslation("nexus");
  const { data, isPending, isError, refetch } = useRegistryProjects();
  const projectId = useConversationProjectFilter((state) => state.projectId);
  const select = useConversationProjectFilter((state) => state.select);
  const [search, setSearch] = useState("");
  const active = data?.find((project) => project.id === projectId);
  useEffect(() => {
    if (data && !isError && projectId !== null && !active) select(null);
  }, [active, data, isError, projectId, select]);

  const label = t(I18nKey.PROJ$CHOOSE_WORKSPACE);
  const noProject = t(I18nKey.PROJ$PERSONAL_WORKSPACE);
  const searchLabel = t(I18nKey.PROJ$SEARCH_PROJECTS);
  const term = search.trim().toLocaleLowerCase();
  const projects = (data ?? [])
    .filter((project) => project.name.toLocaleLowerCase().includes(term))
    .sort((a, b) => a.name.localeCompare(b.name));
  const name =
    active?.name ??
    (projectId !== null && isPending ? t(I18nKey.HOME$LOADING) : noProject);
  const items = [
    { id: "none", name: noProject },
    ...projects.map((project) => ({ id: project.id, name: project.name })),
  ];

  return (
    <DialogTrigger
      onOpenChange={(open) => {
        if (open) setSearch("");
      }}
    >
      <Button
        data-testid="sidebar-project-switcher"
        aria-label={`${label} · ${name}`}
        className={cn(
          "mb-2 flex h-9 w-full shrink-0 items-center rounded-lg text-sm font-medium text-contrast hover:bg-contrast/6 focus-visible:outline focus-visible:outline-offset-2",
          collapsed ? "justify-center" : "gap-2.5 px-2.5 text-left",
        )}
      >
        <span className="grid size-6 shrink-0 place-items-center rounded-md border border-contrast/10 bg-canvas-base text-muted">
          {active ? (
            <Folder size={14} aria-hidden />
          ) : (
            <Layers2 size={14} aria-hidden />
          )}
        </span>
        {!collapsed && (
          <>
            <span title={name} className="min-w-0 flex-1 truncate">
              {name}
            </span>
            <ChevronsUpDown
              size={13}
              className="shrink-0 text-muted"
              aria-hidden
            />
          </>
        )}
      </Button>
      <Popover
        placement={collapsed ? "right top" : "bottom start"}
        offset={4}
        className="z-[60] w-[min(300px,calc(100vw-24px))] rounded-xl border border-contrast/10 bg-canvas-base p-1.5 text-contrast shadow-lg"
      >
        <Dialog
          aria-label={label}
          className="outline-none"
          data-testid="project-switcher-menu"
        >
          {({ close }) => (
            <>
              <div className="px-2.5 pb-2 pt-1.5 text-xs font-semibold text-muted">
                {label}
              </div>
              <label className="mx-1 mb-1.5 flex items-center gap-2 rounded-md border border-contrast/10 px-2.5 text-muted focus-within:border-contrast/40">
                <Search size={14} aria-hidden />
                {/* The search owns focus until the user enters the list. */}
                <input
                  aria-label={searchLabel}
                  placeholder={searchLabel}
                  value={search}
                  onChange={(event) => setSearch(event.target.value)}
                  className="h-8 w-full min-w-0 bg-transparent text-sm text-contrast outline-none"
                />
              </label>
              <ListBox
                aria-label={t(I18nKey.PROJ$TITLE)}
                items={items}
                selectionMode="single"
                selectionBehavior="toggle"
                disallowEmptySelection
                selectedKeys={[projectId ?? "none"]}
                onSelectionChange={(keys) => {
                  if (keys === "all") return;
                  const key = [...keys][0];
                  if (key === undefined) return;
                  const next = key === "none" ? null : Number(key);
                  close();
                  if (next !== projectId) onSelect(next);
                }}
                className="max-h-56 overflow-y-auto outline-none"
              >
                {({ id, name: itemName }) => (
                  <ListBoxItem
                    id={id}
                    textValue={itemName}
                    data-testid={`project-switcher-option-${id}`}
                    className="flex min-h-9 cursor-pointer items-center gap-2.5 rounded-md px-2.5 py-1.5 text-sm outline-none data-[focused]:bg-contrast/8 data-[hovered]:bg-contrast/6 data-[selected]:font-semibold"
                  >
                    {({ isSelected }) => (
                      <>
                        {id === "none" ? (
                          <Layers2
                            size={15}
                            className="shrink-0 text-muted"
                            aria-hidden
                          />
                        ) : (
                          <Folder
                            size={15}
                            className="shrink-0 text-muted"
                            aria-hidden
                          />
                        )}
                        <span
                          title={itemName}
                          className="min-w-0 flex-1 truncate"
                        >
                          {itemName}
                        </span>
                        {isSelected && (
                          <Check size={15} className="shrink-0" aria-hidden />
                        )}
                      </>
                    )}
                  </ListBoxItem>
                )}
              </ListBox>
              {isPending && (
                <p role="status" className="px-2.5 py-2 text-xs text-muted">
                  {t(I18nKey.HOME$LOADING)}
                </p>
              )}
              {isError && (
                <button
                  type="button"
                  onClick={() => void refetch()}
                  className="mx-1 w-[calc(100%-8px)] rounded-md px-2 py-2 text-left text-xs text-contrast hover:bg-contrast/8"
                >
                  {t(I18nKey.LAUNCH$TRY_AGAIN)}
                </button>
              )}
              {!isPending && !isError && projects.length === 0 && (
                <p className="px-2.5 py-2 text-xs text-muted">
                  {t(term ? I18nKey.COMMON$NO_RESULTS : I18nKey.PROJ$EMPTY)}
                </p>
              )}
            </>
          )}
        </Dialog>
      </Popover>
    </DialogTrigger>
  );
}
