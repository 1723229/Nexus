import styles from "#/components/features/chat/composer.module.css";
import { useEffect, useRef, type RefObject } from "react";
import { Cable, Check, Sparkles, X } from "lucide-react";
import { useTranslation } from "react-i18next";
import { useRegistrySkills } from "#/hooks/query/use-skill-registry";
import { useMcpServers } from "#/hooks/query/use-mcp-registry";
import { useCloseOnEscape } from "#/hooks/use-close-on-escape";
import { useClickOutsideElement } from "#/hooks/use-click-outside-element";
import { I18nKey } from "#/i18n/declaration";
import {
  useResourceChoices,
  type ResourceChoice,
} from "#/stores/resource-choices";
import { focusContentEditableAtEnd } from "../chat/utils/chat-input.utils";
import { skillStarterPrompt } from "./skill-starter-prompt";

export function ChatResources({
  inputRef,
}: {
  inputRef: RefObject<HTMLDivElement | null>;
}) {
  const { t } = useTranslation("nexus");
  const { choices, remove } = useResourceChoices();
  if (!choices.length) return null;
  return (
    <div className={styles.resources}>
      {choices.map((item) => {
        const Icon = item.kind === "skill" ? Sparkles : Cable;
        const label = t(
          item.kind === "skill"
            ? I18nKey.RESOURCE$SKILL_NAME
            : I18nKey.RESOURCE$SERVER_NAME,
          { name: item.name },
        );
        return (
          <button
            type="button"
            key={`${item.kind}-${item.resource_id}`}
            className={styles.resourceChip}
            data-kind={item.kind}
            data-testid={`composer-${item.kind}-${item.resource_id}`}
            title={`${t(I18nKey.MODEL$REMOVE)} ${label}`}
            aria-label={`${t(I18nKey.MODEL$REMOVE)} ${label}`}
            onClick={() => {
              remove(item);
              focusContentEditableAtEnd(inputRef.current);
            }}
          >
            <Icon className={styles.chipKindIcon} size={13} />
            <X className={styles.chipRemoveIcon} size={13} />
            <span>{label}</span>
          </button>
        );
      })}
    </div>
  );
}

export function ResourcePicker({
  triggerRef,
  onClose,
  onPick,
}: {
  triggerRef: RefObject<HTMLButtonElement | null>;
  onClose: () => void;
  onPick: (choice: ResourceChoice, prompt?: string) => void;
}) {
  const { t } = useTranslation("nexus");
  const choices = useResourceChoices((state) => state.choices);
  const skills = useRegistrySkills();
  const servers = useMcpServers();
  const panel = useClickOutsideElement<HTMLDivElement>(onClose, triggerRef);
  const closeButton = useRef<HTMLButtonElement>(null);
  useCloseOnEscape(true, onClose, triggerRef);
  useEffect(() => {
    closeButton.current?.focus();
  }, []);
  const resources: (ResourceChoice & { prompt?: string })[] = [
    ...(skills.data ?? []).flatMap((skill) =>
      skill.published
        ? [
            {
              kind: "skill" as const,
              resource_id: skill.id,
              version_id: skill.published.id,
              name: skill.name,
              prompt: skillStarterPrompt(
                t,
                skill.name,
                skill.published.triggers,
              ),
            },
          ]
        : [],
    ),
    ...(servers.data ?? []).flatMap((server) =>
      server.version_id
        ? [
            {
              kind: "mcp" as const,
              resource_id: server.id,
              version_id: server.version_id,
              name: server.name,
            },
          ]
        : [],
    ),
  ];
  return (
    <div
      ref={panel}
      className={styles.picker}
      role="dialog"
      aria-label={t(I18nKey.RESOURCE$SKILLS_AND_MCP)}
      data-testid="new-chat-resources"
    >
      <header>
        <strong>{t(I18nKey.RESOURCE$SKILLS_AND_MCP)}</strong>
        <button
          type="button"
          ref={closeButton}
          aria-label={t(I18nKey.BUTTON$CLOSE)}
          onClick={() => {
            onClose();
            triggerRef.current?.focus();
          }}
        >
          <X size={16} />
        </button>
      </header>
      {resources.map(({ prompt, ...choice }) => {
        const selected = choices.some(
          (item) =>
            item.kind === choice.kind &&
            item.resource_id === choice.resource_id,
        );
        const Icon = choice.kind === "skill" ? Sparkles : Cable;
        return (
          <button
            key={`${choice.kind}-${choice.resource_id}`}
            type="button"
            aria-pressed={selected}
            onClick={() => onPick(choice, prompt)}
          >
            <Icon size={15} />
            <span>
              {t(
                choice.kind === "skill"
                  ? I18nKey.RESOURCE$SKILL_NAME
                  : I18nKey.RESOURCE$SERVER_NAME,
                { name: choice.name },
              )}
            </span>
            {selected && <Check size={14} />}
          </button>
        );
      })}
      {(skills.isLoading || servers.isLoading) && (
        <p role="status">{t(I18nKey.RESOURCE$LOADING_RESOURCES)}</p>
      )}
      {(skills.isError || servers.isError) && (
        <p role="alert">{t(I18nKey.RESOURCE$COULD_NOT_LOAD_RESOURCES)}</p>
      )}
      {skills.isSuccess && servers.isSuccess && !resources.length && (
        <p>{t(I18nKey.RESOURCE$NO_PUBLISHED_RESOURCES_AVAILABLE)}</p>
      )}
    </div>
  );
}
