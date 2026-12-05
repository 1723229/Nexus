import { SECRETS_HANDLERS } from "./secrets-handlers";
import {
  SETTINGS_HANDLERS,
  MOCK_DEFAULT_USER_SETTINGS,
  resetTestHandlersMockSettings,
} from "./settings-handlers";
import { AUTH_HANDLERS } from "./auth-handlers";

export const handlers = [
  ...SECRETS_HANDLERS,
  ...SETTINGS_HANDLERS,
  ...AUTH_HANDLERS,
];

export { MOCK_DEFAULT_USER_SETTINGS, resetTestHandlersMockSettings };
