import { useConversationStore } from "#/stores/conversation-store";
import styles from "./skill-library.module.css";
import { useTranslation } from "react-i18next";
import { useNavigation } from "#/context/navigation-context";
import { skillStarterPrompt } from "#/components/features/skills/skill-starter-prompt";
import {
  homePromptDraftKey,
  useResourceChoices,
} from "#/stores/resource-choices";
import { I18nKey } from "#/i18n/declaration";

import type {
  Skill,
  SkillVersion,
} from "#/api/skill-registry/skill-registry.api";

export function TrySkillButton({
  skill,
  version,
  label = I18nKey.SKILLREG$TRY,
  testId,
  onStart,
}: {
  skill: Skill;
  version: SkillVersion;
  label?: I18nKey;
  testId: string;
  onStart?: () => void;
}) {
  const { t } = useTranslation("nexus");
  const { navigate } = useNavigation();
  return (
    <button
      type="button"
      className={`${styles.useButton} shrink-0 rounded-full border border-border bg-surface px-3 py-1.5 text-xs font-semibold text-contrast hover:bg-interactive-hover`}
      title={t(I18nKey.RESOURCE$TRY_IN_A_NEW_CHAT)}
      data-testid={testId}
      onClick={(event) => {
        event.stopPropagation();
        useResourceChoices.getState().add({
          kind: "skill",
          resource_id: skill.id,
          version_id: version.id,
          name: skill.name,
        });
        const { accountId } = useResourceChoices.getState();
        if (accountId != null) {
          const key = homePromptDraftKey(accountId);
          const prompt = skillStarterPrompt(t, skill.name, version.triggers);
          try {
            if (!sessionStorage.getItem(key))
              sessionStorage.setItem(key, prompt);
          } catch {
            useConversationStore
              .getState()
              .restoreMessageToInputIfEmpty(prompt);
          }
        }
        onStart?.();
        navigate("/conversations");
      }}
    >
      {t(label)}
    </button>
  );
}
