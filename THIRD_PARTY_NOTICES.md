# Third-party notices

Parts of the ACP session layer, the schedule engine and the chat client's session socket were ported or adapted from
OpenHands projects, which are released under the MIT License. Each ported file names its source in its header comment; the
lists below say which files that is. Files that only follow a design (the websocket frame set and the replay order, for
example) say "follows" in their header and were written for this project.

## software-agent-sdk

Copyright (c) 2026 OpenHands contributors. MIT License (text below).

| File here | Source |
| --- | --- |
| `backend/src/infrastructure/acp/contracts.py` | `openhands-sdk/openhands/sdk/agent/acp_contracts.py` (adapted) |
| `backend/src/infrastructure/acp/errors.py` | `openhands-sdk/openhands/sdk/agent/acp_agent.py` (error classification) |
| `backend/src/infrastructure/acp/idle.py` | `openhands-sdk/openhands/sdk/agent/acp_agent.py` (idle watchdog) |
| `backend/src/infrastructure/acp/mcp_servers.py` | `openhands-sdk/openhands/sdk/agent/acp_agent.py` (MCP server conversion, adapted) |
| `backend/src/infrastructure/acp/providers.py` | `openhands-sdk/openhands/sdk/settings/acp_providers.py` (adapted) |
| `backend/src/infrastructure/acp/session.py` | `openhands-sdk/openhands/sdk/agent/acp_agent.py` (session handling, adapted) |
| `backend/src/infrastructure/acp/skills.py` | `openhands-sdk/openhands/sdk/agent/acp_skills.py` |
| `backend/src/infrastructure/acp/stream.py` | `openhands-sdk/openhands/sdk/agent/stream_context.py` |
| `backend/src/modules/session/pubsub.py` | `openhands-agent-server/openhands/agent_server/pub_sub.py` |
| `frontend/src/session/stream.ts` | the software-agent-sdk conversation event stream |

## automation

Copyright (c) 2026 OpenHands contributors. MIT License (text below).

| File here | Source |
| --- | --- |
| `backend/src/modules/schedule/cron.py` | `openhands/automation/utils/cron.py` |
| `backend/src/modules/schedule/scheduler.py` | `openhands/automation/scheduler.py` (the polling core, rewritten for this project's tables) |
| `backend/src/modules/schedule/health.py` | `openhands/automation/utils/unhealthy.py` (the two stopping rules, rewritten) |

## OpenHands

Copyright (c) 2025 OpenHands contributors. MIT License (text below).

| File here | Source |
| --- | --- |
| `frontend/src/session/batcher.ts` | `src/utils/streaming-delta-batcher.ts` |
| `frontend/src/session/cursor.ts` | `src/utils/session-seq-cursor.ts` |
| `frontend/src/session/store.ts` | `src/stores/use-event-store.ts` (onto zustand) |
| `frontend/src/session/slots.ts` | `src/utils/handle-event-for-ui.ts` (the slot part) |
| `frontend/src/session/visibility.ts` | `src/hooks/use-page-visibility-reconnect.ts` |
| `frontend/src/session/controller.ts` | follows `src/contexts/conversation-websocket-context.tsx` |
| `frontend/src/session/frames.ts` | follows `src/types/agent-server/session-frames.ts` |
| `frontend/src/session/history.ts` | shaped after `src/hooks/query/conversation-history-query-options.ts` |

## License text

```
MIT License

Copyright (c) the OpenHands contributors named above

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```
