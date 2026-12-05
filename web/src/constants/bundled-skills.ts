/** The categories a skill can carry in the skill list. */

export const SKILL_CATEGORY_IDS = [
  "automations",
  "environment",
  "code-hosting",
  "agent-authoring",
  "code-quality",
  "integrations",
  "writing",
  "design",
  "other",
] as const;

export type SkillCategoryId = (typeof SKILL_CATEGORY_IDS)[number];
