# Platform core

This first platform slice keeps the backend divided into vertical modules. HTTP routes
only assemble requests and responses. Services apply membership and state rules. The
ACP and storage adapters live in infrastructure so a worker, sandbox, or remote runner
can be introduced without changing conversation records.

```mermaid
flowchart LR
    UI[Web client] --> API[FastAPI API]
    API --> DOMAIN[Team · Project · Agent · Conversation · Turn]
    DOMAIN --> DB[(PostgreSQL)]
    DOMAIN --> QUEUE[Taskiq + Redis]
    QUEUE --> EXEC[Session actor]
    EXEC --> ACP[ACP adapter]
    ACP --> CODEX[Codex]
    ACP --> CLAUDE[Claude Code]
    ACP --> DSH[DSH]
    DOMAIN --> MCP[MCP bindings]
    DOMAIN --> S3[(S3 / MinIO)]
```

## Core boundaries

| Capability | HTTP area | Stored data | Notes |
| --- | --- | --- | --- |
| Teams and projects | `/api/teams`, `/api/projects` | members and roles | A team groups projects. A project scopes conversations, files, MCP bindings and turns. |
| Agent definitions | `/api/agents` | definitions, versions, provider credentials | A conversation may select an agent. The provider is validated against the ACP registry. |
| Conversation | `/api/convos`, `/api/messages` | ordered message tree | A prompt writes the user message and creates an idempotent turn in one transaction. |
| Turns and events | `/api/conversations/{id}/events` | turns with their lease, durable session events | Durable events are numbered per conversation and read over REST with `after_seq`, `before_seq`, `limit` and `turn_id`. Streaming deltas are never stored. |
| ACP providers | `/api/acp/providers`, `/api/models`, `/api/endpoints/reasoning-capabilities` | deployment configuration | Codex, Claude Code and DSH are process adapters. Commands are configured by environment variables. MCP is passed to providers that advertise the transport. The models and reasoning efforts a provider offers are read from its agent (see below). |
| MCP | `/api/mcp` | servers and project bindings | Bound servers are passed to an ACP session when the provider supports the transport. |
| Skills | `/api/skills` | versions, evaluation and evolution | What its owner saves (create, edit, upload of `SKILL.md`) is published at once and the version it replaces is archived, so a skill has one live version. A proposed version (`evolve`) is a draft that moves through evaluation and review to published, and records its parent. An agent's session is given the live versions of the skills its published version lists. |
| Files | `/api/files` | file metadata | Bytes go through the S3-compatible adapter. Tests use the memory adapter. |
| Schedules | `/api/schedules` | jobs, executions, stop events | See [Schedules](#schedules). Each fire creates the same conversation, message and turn records as an interactive prompt. |
| Notifications | `/api/notifications` | user notifications | Read state is stored per user. |
| Market | `/api/market/assets` | assets and installs | Published assets can be installed once per user. |

The web client uses the unversioned `/api` contract.  `/api` remains mounted for
existing integrations.  `/api/convos` and `/api/messages` translate
the client message shape into the same conversation and turn services used by the
operator-facing endpoints.  Messages have stable ids, parent ids, content blocks and
attachment metadata, so edits and regenerated responses remain in one conversation tree.

## Turn lifecycle

```mermaid
stateDiagram-v2
    [*] --> queued
    queued --> running: claimed
    running --> waiting_user
    waiting_user --> running
    running --> succeeded
    running --> failed
    running --> failed: lease expired
    queued --> cancelled
    running --> cancelled
    failed --> queued: retry (a new turn)
    cancelled --> queued: retry (a new turn)
```

A prompt stores the user message and a queued turn in one transaction, then hands the
turn id to `dispatch_turn`. In `taskiq` mode that is a message for a worker; in `local`
mode this process runs it. A broker that cannot take the message raises and the turn stays
queued, with no silent fallback. Either way the claim in the database decides who runs a
turn, so a message delivered twice runs it once, and a conversation holds at most one
unfinished turn.

The session actor that holds the turn starts the configured ACP process, resumes the
conversation's agent session, records durable events in the conversation journal, and
keeps the turn's lease alive. When the turn ends, one transaction writes its final state,
the assistant message (also after a failure or a cancel), the closing event and the
notification. A scheduled task reclaims turns whose lease ran out and fails them with
`lease_expired`, so a crashed worker never leaves a turn running forever.

## Session websocket

`/api/conversations/{id}/session` carries a conversation's live frames and its commands. No credential travels in the URL. The first frame must be `{type: "auth", token}` with the Bearer access token, within 10 seconds, or the socket closes with 4401. A conversation the account cannot read closes it with 4004, and an origin outside `CORS_ORIGINS` with 4403. A full subscriber list, too many sockets for one account, or a client too slow to read closes it with 1013. The token is checked once, at the handshake, through `auth.resolve_principal`. Every 5 minutes the account is looked at again, and a deleted or deactivated account closes the socket with 4401.

`?after_seq=N` continues from the last event seen, `-1` replays the whole history and leaving it out sends live frames only. The server subscribes first and buffers, then sends `sync` with the end of the history, replays the journal, and goes live. A durable frame is sent only when its `seq` is the next one, so replay and live never interleave and nothing is sent twice. A gap means a Redis message was lost, and the journal is read again, which also happens every 5 seconds anyway.

Server frames: `sync`, `durable` (a stored event with its `seq`), `item_started`, `delta`, `item_aborted`, `ack` and `error`. Only durable frames are stored, so a lost transient frame costs a typing effect and nothing else. A client ignores frame types it does not know.

Client commands, each with a `client_request_id` that the `ack` or `error` repeats: `prompt`, `stop`, `retry`, `set_model`, `set_reasoning_effort` and `permission_response`. Only project owners and editors may send them. A viewer follows the conversation and is refused every command. A permission answer must name an option the agent offered, or it selects nothing.

A turn's frames travel from the process that holds the agent (the API in `local` mode, a taskiq worker in `taskiq` mode) to the Redis channel `session:{conversation_id}`, and from there to every API process's listener and its sockets. Redis is required: the application does not start without it. The frame size limit (4 MiB) and the per-connection queue limit (16 MiB) are provisional, to be set from measured traffic. A reverse proxy has to pass the `Upgrade` and `Connection` headers and allow long idle reads.

## Models and reasoning efforts

The pickers of the chat client need a provider's choices before any conversation exists, and only the agent knows them. So
`/api/models` and `/api/endpoints/reasoning-capabilities` start the provider's agent in a scratch directory under
`RUNNER_WORKSPACE_ROOT`, open a session, read its model and reasoning-effort options and end the process. The answer is
kept for 5 minutes, a provider that is being asked is started once however many ask, and at most two are started at a time.
A provider that cannot be started has no models and no efforts, and a warning is logged; that answer is kept for 30 seconds
only. Models are listed by label: the name the agent gives them, or `group/name` where two share a name; the server maps a label back to the agent's own value. The agent's own default effort, which it spells as an empty value,
is not listed. Inside a conversation the options of that conversation's session are authoritative.

## Schedules

A schedule is a cron expression, a timezone and a prompt that is sent to a new conversation of its project each time it
fires. They run only through the taskiq scheduler and a worker, in either `RUN_EXECUTION_MODE`: nothing else polls them.

- The `schedules.poll` task runs every minute. It reads the enabled jobs in batches of 50 under `FOR UPDATE SKIP LOCKED`, so
  several schedulers split the work, and stamps each job it read so a large table is walked in turn.
- A job is due when a fire time has passed since its last trigger (since its creation, for a job that never fired). A
  scheduler that was down fires what it missed once, at the latest fire time, and a new job does not catch up on the past.
- Each fire is one `schedule_executions` row, unique on (job, tick), where the tick is the fire time. A fire that is repeated
  or sent twice is stored once, and a row claimed by one worker is not run by another. A message the broker lost is sent again
  after 2 minutes; a run that started and never made a turn is failed as lost after 10.
- `overlap_policy` says what happens when a fire comes while the previous run is still going: `skip` records it as skipped
  (the default), `allow` runs it beside the other.
- A cron expression that cannot be evaluated stops the job (`invalid_schedule`). A job that keeps failing is stopped as well,
  by either of two rules read from its latest runs: `SCHEDULE_FAILURE_DISABLE_THRESHOLD` runs in a row that failed for a
  reason a retry cannot change, or `SCHEDULE_CONSECUTIVE_FAILURE_DISABLE_THRESHOLD` failed runs in a row with no success within
  `SCHEDULE_FAILURE_WINDOW_HOURS`. A stop is recorded in `schedule_disable_events`; counting starts again after the newest one,
  so a job the owner turned back on is not stopped again by the failures that stopped it.
- Creating a job takes a `clientRequestId`, and a repeat of it returns the first job. An edit takes the `configRevision` it
  was made from and answers 409 when the job changed since. `POST /api/schedules/{id}/run` runs a job now whatever its state,
  in the request, and answers with the conversation.
- `SCHEDULE_MIN_INTERVAL_SECONDS` is the shortest gap a cron expression may have, and `SCHEDULE_MAX_PER_USER` caps an account's
  jobs. Attaching files to a schedule is not supported and is refused. Triggers other than time (webhooks, events) do not exist.

## Configuration

Set `ACP_CODEX_COMMAND`, `ACP_CLAUDE_COMMAND` and `ACP_DSH_COMMAND` to the installed
ACP wrappers. Codex and Claude Code default to their official `npx` wrappers, DSH to the
pinned version of its package. A session is given the MCP servers of its project that use a transport
the agent advertised in `initialize`; the others are left out and the turn says so (`mcp_skipped`). `ACP_AUTO_APPROVE` controls whether the local host automatically picks
an `allow_once` ACP permission option. Keep it disabled when approval must be explicit.
Set `RUN_EXECUTION_MODE=taskiq` when turns must be handed to a worker. The local mode is
the default for a single-process deployment. Scheduled jobs need the taskiq scheduler and a worker in
any mode: nothing else polls them. Provider credentials are encrypted with `SECRET_KEY` and injected only into the ACP
child process. `RUNNER_WORKSPACE_ROOT` controls local workspaces. Configure
`OBJECT_STORAGE_*` for S3 or MinIO. An incomplete object-storage configuration falls
back to the in-memory adapter used by tests.

The first slice intentionally keeps the execution backend behind a protocol. Docker
sandboxes, remote runners, and snapshot persistence can implement that protocol later
without changing the HTTP or database contracts.
