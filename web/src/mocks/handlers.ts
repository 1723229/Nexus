import { SECRETS_HANDLERS } from "./secrets-handlers";
import { GIT_REPOSITORY_HANDLERS } from "./git-repository-handlers";
import {
  SETTINGS_HANDLERS,
  MOCK_DEFAULT_USER_SETTINGS,
  resetTestHandlersMockSettings,
} from "./settings-handlers";
import { AUTH_HANDLERS } from "./auth-handlers";

export const handlers = [
  ...SECRETS_HANDLERS,
  ...GIT_REPOSITORY_HANDLERS,
  ...SETTINGS_HANDLERS,
  ...AUTH_HANDLERS,
];

export { MOCK_DEFAULT_USER_SETTINGS, resetTestHandlersMockSettings };
