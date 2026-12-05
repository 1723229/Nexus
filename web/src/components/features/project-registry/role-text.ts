import { I18nKey } from "#/i18n/declaration";
import type { ProjectRole } from "#/api/project-registry/project-registry.api";

export const ROLE_TEXT: Record<ProjectRole, I18nKey> = {
  maintainer: I18nKey.PROJ$ROLE_MAINTAINER,
  member: I18nKey.PROJ$ROLE_MEMBER,
  viewer: I18nKey.PROJ$ROLE_VIEWER,
};

export const ROLES: ProjectRole[] = ["maintainer", "member", "viewer"];
