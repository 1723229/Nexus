# ACP provider switch report

## Changes

- Added `ACP_DEFAULT_PROVIDER`, defaulting to `dsh`, and `ACP_ENABLED_PROVIDERS` to runtime settings.
- Made the built-in ACP registry mark each adapter enabled from the configured allow-list. An unset allow-list keeps `codex`, `claude-code`, and `dsh` enabled.
- Made conversation payload/schema defaults, schedule execution, and schedule-trigger validation use the configured default provider.
- Updated `/api/config`, `/api/endpoints`, `/api/models`, and file endpoint configuration to enumerate only enabled providers, order the configured default first, through endpoint order.
- Added regression tests for settings defaults, registry filtering, API catalog filtering/default ordering, dynamic conversation defaults, and disabled provider rejection for conversations and schedule runs.

## Verification

Initial test run before implementation showed the three new tests failing as expected because the settings fields were absent, registry filtering was missing, and the API catalog remained hard-coded.

Commands run after implementation

- `.venv\\Scripts\\python.exe -m pytest -q backend/tests/unit/infrastructure/acp backend/tests/unit/infrastructure/config/test_settings.py backend/tests/unit/interfaces/test_platform_api.py backend/tests/unit/modules/test_schedule_dedup.py`
  - 57 passed.
- `.venv\\Scripts\\python.exe -m ruff check backend/src/infrastructure/acp/registry.py backend/src/interfaces/api/chat/bootstrap.py backend/src/interfaces/api/chat/common.py backend/src/modules/conversation/schemas.py backend/src/modules/schedule/service.py backend/src/modules/schedule/tasks.py backend/tests/unit/infrastructure/acp/test_registry.py backend/tests/unit/interfaces/test_platform_api.py backend/tests/unit/infrastructure/config/test_settings.py`
  - All checks passed.
- Final isolated rerun of the ACP registry and settings tests
  - 6 passed.

## Unresolved

- No Hermes Agent Server or MCP logic was changed.
- The repository contains unrelated pre-existing dirty files. They were left untouched.
- A later broader rerun was blocked during test collection by a concurrent `ConversationMessage` model change that places a defaulted `run_id` before required dataclass fields. The model is outside this slice and was left untouched.
