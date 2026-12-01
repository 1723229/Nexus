-- First platform schema for deployments that already contain the boilerplate
-- account tables.  The statements are idempotent so an operator can rerun this
-- file after an interrupted rollout.

-- The first local platform schema is still free to rename tables.  Keep the
-- deployment script idempotent while making domain ownership visible in the
-- database itself.
DO $$
BEGIN
    IF to_regclass('public.api_keys') IS NOT NULL
       AND to_regclass('public.user_api_keys') IS NULL THEN
        ALTER TABLE api_keys RENAME TO user_api_keys;
    END IF;
    IF to_regclass('public.key_usage') IS NOT NULL
       AND to_regclass('public.user_api_key_usage') IS NULL THEN
        ALTER TABLE key_usage RENAME TO user_api_key_usage;
    END IF;
    IF to_regclass('public.rate_limits') IS NOT NULL
       AND to_regclass('public.user_rate_limits') IS NULL THEN
        ALTER TABLE rate_limits RENAME TO user_rate_limits;
    END IF;
    IF to_regclass('public.roles') IS NOT NULL
       AND to_regclass('public.role_definitions') IS NULL THEN
        ALTER TABLE roles RENAME TO role_definitions;
    END IF;
    IF to_regclass('public.tiers') IS NOT NULL
       AND to_regclass('public.user_tiers') IS NULL THEN
        ALTER TABLE tiers RENAME TO user_tiers;
    END IF;
    IF to_regclass('public.notifications') IS NOT NULL
       AND to_regclass('public.user_notifications') IS NULL THEN
        ALTER TABLE notifications RENAME TO user_notifications;
    END IF;
    IF to_regclass('public.provider_credentials') IS NOT NULL
       AND to_regclass('public.agent_provider_credentials') IS NULL THEN
        ALTER TABLE provider_credentials RENAME TO agent_provider_credentials;
    END IF;
    IF to_regclass('public.user') IS NOT NULL
       AND to_regclass('public.user_accounts') IS NULL THEN
        ALTER TABLE "user" RENAME TO user_accounts;
    END IF;
    IF to_regclass('public.teams') IS NOT NULL
       AND to_regclass('public.team_definitions') IS NULL THEN
        ALTER TABLE teams RENAME TO team_definitions;
    END IF;
    IF to_regclass('public.projects') IS NOT NULL
       AND to_regclass('public.project_definitions') IS NULL THEN
        ALTER TABLE projects RENAME TO project_definitions;
    END IF;
    IF to_regclass('public.conversations') IS NOT NULL
       AND to_regclass('public.conversation_sessions') IS NULL THEN
        ALTER TABLE conversations RENAME TO conversation_sessions;
    END IF;
    IF to_regclass('public.skills') IS NOT NULL
       AND to_regclass('public.skill_definitions') IS NULL THEN
        ALTER TABLE skills RENAME TO skill_definitions;
    END IF;
END
$$;

ALTER INDEX IF EXISTS idx_api_keys_user_active RENAME TO idx_user_api_keys_user_active;
ALTER INDEX IF EXISTS idx_api_keys_prefix RENAME TO idx_user_api_keys_prefix;
ALTER INDEX IF EXISTS idx_api_keys_expires_at RENAME TO idx_user_api_keys_expires_at;
ALTER INDEX IF EXISTS idx_key_usage_key_created RENAME TO idx_user_api_key_usage_key_created;
ALTER INDEX IF EXISTS idx_key_usage_user_created RENAME TO idx_user_api_key_usage_user_created;
ALTER INDEX IF EXISTS idx_key_usage_endpoint RENAME TO idx_user_api_key_usage_endpoint;
ALTER INDEX IF EXISTS idx_key_usage_status RENAME TO idx_user_api_key_usage_status;
ALTER INDEX IF EXISTS idx_key_usage_created RENAME TO idx_user_api_key_usage_created;
ALTER INDEX IF EXISTS ix_notifications_user_id RENAME TO ix_user_notifications_user_id;
ALTER INDEX IF EXISTS pk_user RENAME TO pk_user_accounts;
ALTER INDEX IF EXISTS pk_teams RENAME TO pk_team_definitions;
ALTER INDEX IF EXISTS uq_teams_name RENAME TO uq_team_definitions_name;
ALTER INDEX IF EXISTS ix_teams_created_by RENAME TO ix_team_definitions_created_by;
ALTER INDEX IF EXISTS pk_projects RENAME TO pk_project_definitions;
ALTER INDEX IF EXISTS uq_projects_team_name RENAME TO uq_project_definitions_team_name;
ALTER INDEX IF EXISTS ix_projects_team_id RENAME TO ix_project_definitions_team_id;
ALTER INDEX IF EXISTS pk_conversations RENAME TO pk_conversation_sessions;
ALTER INDEX IF EXISTS ix_conversations_project_id RENAME TO ix_conversation_sessions_project_id;
ALTER INDEX IF EXISTS pk_skills RENAME TO pk_skill_definitions;

CREATE TABLE IF NOT EXISTS team_definitions (
    id bigserial PRIMARY KEY,
    name varchar(120) NOT NULL,
    created_by bigint NOT NULL REFERENCES user_accounts(id) ON DELETE RESTRICT,
    description varchar(500),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_team_definitions_name ON team_definitions (name);
CREATE INDEX IF NOT EXISTS ix_team_definitions_created_by ON team_definitions (created_by);

CREATE TABLE IF NOT EXISTS team_members (
    team_id bigint NOT NULL REFERENCES team_definitions(id) ON DELETE CASCADE,
    user_id bigint NOT NULL REFERENCES user_accounts(id) ON DELETE CASCADE,
    role varchar(20) NOT NULL DEFAULT 'member',
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz,
    PRIMARY KEY (team_id, user_id)
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_team_members_team_user ON team_members (team_id, user_id);

CREATE TABLE IF NOT EXISTS project_definitions (
    id bigserial PRIMARY KEY,
    team_id bigint NOT NULL REFERENCES team_definitions(id) ON DELETE CASCADE,
    name varchar(120) NOT NULL,
    created_by bigint NOT NULL REFERENCES user_accounts(id) ON DELETE RESTRICT,
    description text,
    instructions text,
    context_revision integer NOT NULL DEFAULT 0,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz
);
ALTER TABLE project_definitions ADD COLUMN IF NOT EXISTS instructions text;
ALTER TABLE project_definitions ADD COLUMN IF NOT EXISTS context_revision integer NOT NULL DEFAULT 0;
CREATE UNIQUE INDEX IF NOT EXISTS uq_project_definitions_team_name ON project_definitions (team_id, name);
CREATE INDEX IF NOT EXISTS ix_project_definitions_team_id ON project_definitions (team_id);

CREATE TABLE IF NOT EXISTS project_members (
    project_id bigint NOT NULL REFERENCES project_definitions(id) ON DELETE CASCADE,
    user_id bigint NOT NULL REFERENCES user_accounts(id) ON DELETE CASCADE,
    role varchar(20) NOT NULL DEFAULT 'viewer',
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz,
    PRIMARY KEY (project_id, user_id)
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_project_members_project_user ON project_members (project_id, user_id);

CREATE TABLE IF NOT EXISTS agent_definitions (
    id bigserial PRIMARY KEY,
    created_by bigint NOT NULL REFERENCES user_accounts(id) ON DELETE RESTRICT,
    name varchar(120) NOT NULL,
    provider varchar(80) NOT NULL,
    description text,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz
);
CREATE TABLE IF NOT EXISTS agent_versions (
    id bigserial PRIMARY KEY,
    agent_id bigint NOT NULL REFERENCES agent_definitions(id) ON DELETE CASCADE,
    version integer NOT NULL,
    config_json text NOT NULL DEFAULT '{}',
    published boolean NOT NULL DEFAULT false,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz,
    CONSTRAINT uq_agent_versions_agent_version UNIQUE (agent_id, version)
);
CREATE TABLE IF NOT EXISTS agent_provider_credentials (
    id bigserial PRIMARY KEY,
    user_id bigint NOT NULL REFERENCES user_accounts(id) ON DELETE CASCADE,
    provider varchar(80) NOT NULL,
    label varchar(120) NOT NULL,
    secret_ciphertext text NOT NULL,
    env_var varchar(120) NOT NULL DEFAULT '',
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz,
    CONSTRAINT uq_agent_provider_credentials_user_provider_label UNIQUE (user_id, provider, label)
);

CREATE TABLE IF NOT EXISTS conversation_sessions (
    id bigserial PRIMARY KEY,
    project_id bigint NOT NULL REFERENCES project_definitions(id) ON DELETE CASCADE,
    created_by bigint NOT NULL REFERENCES user_accounts(id) ON DELETE RESTRICT,
    title varchar(200) NOT NULL,
    agent_id bigint REFERENCES agent_definitions(id) ON DELETE SET NULL,
    provider varchar(80) NOT NULL DEFAULT 'dsh',
    provider_session_id varchar(255),
    session_cwd varchar(500),
    session_status varchar(30) NOT NULL DEFAULT 'idle',
    provider_capabilities_json text,
    selected_model varchar(160),
    selected_reasoning_effort varchar(40),
    injected_fingerprint varchar(64),
    suffix_installed boolean NOT NULL DEFAULT false,
    last_error_code varchar(100),
    last_error_message text,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz
);
ALTER TABLE conversation_sessions ADD COLUMN IF NOT EXISTS provider_session_id varchar(255);
CREATE INDEX IF NOT EXISTS ix_conversation_sessions_project_id ON conversation_sessions (project_id);

CREATE TABLE IF NOT EXISTS conversation_messages (
    id bigserial PRIMARY KEY,
    conversation_id bigint NOT NULL REFERENCES conversation_sessions(id) ON DELETE CASCADE,
    sequence integer NOT NULL,
    role varchar(30) NOT NULL,
    content text NOT NULL,
    created_by bigint NOT NULL REFERENCES user_accounts(id) ON DELETE RESTRICT,
    idempotency_key varchar(255),
    message_id varchar(64) NOT NULL,
    parent_message_id varchar(64),
    sender varchar(80) NOT NULL DEFAULT 'user',
    is_created_by_user boolean NOT NULL DEFAULT true,
    endpoint varchar(120),
    model varchar(160),
    content_json text,
    reasoning_override_json text,
    attachments_json text,
    files_json text,
    is_final boolean NOT NULL DEFAULT true,
    error text,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz,
    CONSTRAINT uq_conversation_messages_sequence UNIQUE (conversation_id, sequence),
    CONSTRAINT uq_conversation_messages_message_id UNIQUE (message_id)
);
ALTER TABLE conversation_messages ADD COLUMN IF NOT EXISTS reasoning_override_json text;
ALTER TABLE conversation_messages ADD COLUMN IF NOT EXISTS artifacts_mode varchar(32);
ALTER TABLE conversation_messages ADD COLUMN IF NOT EXISTS feedback_json text;
CREATE UNIQUE INDEX IF NOT EXISTS ix_conversation_messages_idempotency
    ON conversation_messages (conversation_id, idempotency_key)
    WHERE idempotency_key IS NOT NULL;
CREATE INDEX IF NOT EXISTS ix_conversation_messages_parent_message_id
    ON conversation_messages (parent_message_id);

CREATE TABLE IF NOT EXISTS mcp_servers (
    id bigserial PRIMARY KEY,
    created_by bigint NOT NULL REFERENCES user_accounts(id) ON DELETE RESTRICT,
    name varchar(120) NOT NULL,
    transport varchar(30) NOT NULL,
    endpoint varchar(500) NOT NULL,
    config_json text NOT NULL DEFAULT '{}',
    enabled boolean NOT NULL DEFAULT true,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz
);
ALTER TABLE mcp_servers ADD COLUMN IF NOT EXISTS runtime_json text NOT NULL DEFAULT '{}';
ALTER TABLE mcp_servers ADD COLUMN IF NOT EXISTS secrets_ciphertext text NOT NULL DEFAULT '';
CREATE UNIQUE INDEX IF NOT EXISTS uq_mcp_servers_owner_name ON mcp_servers (created_by, name);
CREATE TABLE IF NOT EXISTS mcp_bindings (
    project_id bigint NOT NULL REFERENCES project_definitions(id) ON DELETE CASCADE,
    server_id bigint NOT NULL REFERENCES mcp_servers(id) ON DELETE CASCADE,
    server_name varchar(120) NOT NULL,
    created_by bigint NOT NULL REFERENCES user_accounts(id) ON DELETE RESTRICT,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz,
    PRIMARY KEY (project_id, server_id),
    CONSTRAINT uq_mcp_bindings_project_server UNIQUE (project_id, server_id),
    CONSTRAINT uq_mcp_bindings_project_name UNIQUE (project_id, server_name)
);

CREATE TABLE IF NOT EXISTS skill_definitions (
    id bigserial PRIMARY KEY,
    created_by bigint NOT NULL REFERENCES user_accounts(id) ON DELETE RESTRICT,
    name varchar(120) NOT NULL,
    description text,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz
);
CREATE TABLE IF NOT EXISTS skill_versions (
    id bigserial PRIMARY KEY,
    skill_id bigint NOT NULL REFERENCES skill_definitions(id) ON DELETE CASCADE,
    version integer NOT NULL,
    content text NOT NULL,
    state varchar(20) NOT NULL DEFAULT 'draft',
    parent_version_id bigint REFERENCES skill_versions(id) ON DELETE SET NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz,
    CONSTRAINT uq_skill_versions_skill_version UNIQUE (skill_id, version)
);
CREATE TABLE IF NOT EXISTS skill_evaluations (
    id bigserial PRIMARY KEY,
    skill_version_id bigint NOT NULL REFERENCES skill_versions(id) ON DELETE CASCADE,
    evaluator_id bigint NOT NULL REFERENCES user_accounts(id) ON DELETE RESTRICT,
    score integer NOT NULL,
    feedback text,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz
);

CREATE TABLE IF NOT EXISTS skill_files (
    id bigserial PRIMARY KEY,
    skill_id bigint NOT NULL REFERENCES skill_definitions(id) ON DELETE CASCADE,
    relative_path varchar(500) NOT NULL,
    object_key varchar(500) NOT NULL UNIQUE,
    filename varchar(255) NOT NULL,
    mime_type varchar(120) NOT NULL,
    bytes integer NOT NULL,
    category varchar(40) NOT NULL DEFAULT 'file',
    is_executable boolean NOT NULL DEFAULT false,
    author bigint NOT NULL REFERENCES user_accounts(id) ON DELETE RESTRICT,
    is_binary boolean NOT NULL DEFAULT false,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz,
    CONSTRAINT uq_skill_files_skill_path UNIQUE (skill_id, relative_path)
);
CREATE INDEX IF NOT EXISTS ix_skill_files_skill_id ON skill_files (skill_id);

CREATE TABLE IF NOT EXISTS schedule_jobs (
    id bigserial PRIMARY KEY,
    project_id bigint NOT NULL REFERENCES project_definitions(id) ON DELETE CASCADE,
    created_by bigint NOT NULL REFERENCES user_accounts(id) ON DELETE RESTRICT,
    name varchar(120) NOT NULL,
    cron varchar(256) NOT NULL,
    prompt text NOT NULL,
    timezone varchar(80) NOT NULL DEFAULT 'UTC',
    provider varchar(80) NOT NULL DEFAULT 'dsh',
    agent_id bigint REFERENCES agent_definitions(id) ON DELETE SET NULL,
    provider_explicit boolean NOT NULL DEFAULT false,
    enabled boolean NOT NULL DEFAULT true,
    overlap_policy varchar(10) NOT NULL DEFAULT 'skip',
    config_revision integer NOT NULL DEFAULT 0,
    client_request_id varchar(128),
    last_triggered_at timestamptz,
    last_polled_at timestamptz,
    disabled_reason varchar(40),
    disabled_detail text,
    disabled_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz,
    CONSTRAINT uq_schedule_jobs_client_request UNIQUE (created_by, client_request_id)
);
CREATE INDEX IF NOT EXISTS ix_schedule_jobs_polling ON schedule_jobs (enabled, last_polled_at);
CREATE TABLE IF NOT EXISTS schedule_executions (
    id bigserial PRIMARY KEY,
    job_id bigint NOT NULL REFERENCES schedule_jobs(id) ON DELETE CASCADE,
    tick varchar(120) NOT NULL,
    status varchar(30) NOT NULL DEFAULT 'queued',
    retry_count integer NOT NULL DEFAULT 0,
    error_code varchar(100),
    error_message text,
    started_at timestamptz,
    finished_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz,
    CONSTRAINT uq_schedule_executions_job_tick UNIQUE (job_id, tick)
);
CREATE INDEX IF NOT EXISTS ix_schedule_executions_job_created ON schedule_executions (job_id, created_at);

CREATE TABLE IF NOT EXISTS session_turns (
    id bigserial PRIMARY KEY,
    conversation_id bigint NOT NULL REFERENCES conversation_sessions(id) ON DELETE CASCADE,
    provider varchar(80) NOT NULL,
    input_message_id varchar(64),
    model varchar(160),
    reasoning_effort varchar(40),
    status varchar(30) NOT NULL DEFAULT 'queued',
    attempt integer NOT NULL DEFAULT 1,
    idempotency_key varchar(255),
    cancel_requested boolean NOT NULL DEFAULT false,
    lease_owner varchar(120),
    lease_expires_at timestamptz,
    error_code varchar(100),
    error_message text,
    stop_reason varchar(40),
    started_at timestamptz,
    finished_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz,
    CONSTRAINT uq_session_turns_idempotency UNIQUE (conversation_id, idempotency_key)
);
CREATE INDEX IF NOT EXISTS ix_session_turns_conversation_id ON session_turns (conversation_id);
CREATE INDEX IF NOT EXISTS ix_session_turns_input_message_id ON session_turns (input_message_id);
CREATE UNIQUE INDEX IF NOT EXISTS uq_session_turns_unfinished ON session_turns (conversation_id)
    WHERE status IN ('queued', 'running', 'waiting_user');
CREATE INDEX IF NOT EXISTS ix_session_turns_lease ON session_turns (lease_expires_at)
    WHERE status IN ('running', 'waiting_user');

-- Conversation-level session event journal.  seq comes from an atomic UPDATE ... RETURNING on the
-- conversation's cursor row inside the insert transaction, so it stays monotonic and never leaves a gap.
CREATE TABLE IF NOT EXISTS conversation_event_cursors (
    conversation_id bigint PRIMARY KEY REFERENCES conversation_sessions(id) ON DELETE CASCADE,
    last_seq integer NOT NULL DEFAULT 0,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz
);
CREATE TABLE IF NOT EXISTS session_events (
    id bigserial PRIMARY KEY,
    conversation_id bigint NOT NULL REFERENCES conversation_sessions(id) ON DELETE CASCADE,
    seq integer NOT NULL,
    event_id varchar(96) NOT NULL,
    event_type varchar(80) NOT NULL,
    payload_json text NOT NULL,
    turn_id bigint REFERENCES session_turns(id) ON DELETE SET NULL,
    attempt_number integer,
    item_id varchar(96),
    item_kind varchar(32),
    schema_version integer NOT NULL DEFAULT 1,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz,
    CONSTRAINT uq_session_events_seq UNIQUE (conversation_id, seq),
    CONSTRAINT uq_session_events_event_id UNIQUE (conversation_id, event_id),
    CONSTRAINT ck_session_events_seq_positive CHECK (seq >= 1)
);
CREATE INDEX IF NOT EXISTS ix_session_events_turn_id ON session_events (conversation_id, turn_id);
CREATE INDEX IF NOT EXISTS ix_session_events_item_id ON session_events (conversation_id, item_id);

ALTER TABLE conversation_messages ADD COLUMN IF NOT EXISTS turn_id bigint REFERENCES session_turns(id) ON DELETE SET NULL;
CREATE INDEX IF NOT EXISTS ix_conversation_messages_turn_id ON conversation_messages (turn_id);
ALTER TABLE schedule_executions ADD COLUMN IF NOT EXISTS turn_id bigint REFERENCES session_turns(id) ON DELETE SET NULL;
CREATE TABLE IF NOT EXISTS schedule_disable_events (
    id bigserial PRIMARY KEY,
    job_id bigint NOT NULL REFERENCES schedule_jobs(id) ON DELETE CASCADE,
    reason varchar(40) NOT NULL,
    source varchar(60) NOT NULL,
    detail text NOT NULL DEFAULT '{}',
    execution_id bigint REFERENCES schedule_executions(id) ON DELETE SET NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz
);
CREATE INDEX IF NOT EXISTS ix_schedule_disable_events_job ON schedule_disable_events (job_id, created_at);

CREATE TABLE IF NOT EXISTS user_notifications (
    id bigserial PRIMARY KEY,
    user_id bigint NOT NULL REFERENCES user_accounts(id) ON DELETE CASCADE,
    kind varchar(80) NOT NULL,
    title varchar(200) NOT NULL,
    body text NOT NULL,
    read_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz
);
CREATE INDEX IF NOT EXISTS ix_user_notifications_user_id ON user_notifications (user_id);

CREATE TABLE IF NOT EXISTS market_assets (
    id bigserial PRIMARY KEY,
    name varchar(120) NOT NULL,
    kind varchar(30) NOT NULL,
    version varchar(50) NOT NULL,
    source_url varchar(500) NOT NULL,
    description text,
    published boolean NOT NULL DEFAULT false,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz
);
CREATE TABLE IF NOT EXISTS market_installs (
    asset_id bigint NOT NULL REFERENCES market_assets(id) ON DELETE CASCADE,
    user_id bigint NOT NULL REFERENCES user_accounts(id) ON DELETE CASCADE,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz,
    PRIMARY KEY (asset_id, user_id),
    CONSTRAINT uq_market_installs_asset_user UNIQUE (asset_id, user_id)
);

CREATE TABLE IF NOT EXISTS user_presets (
    id bigserial PRIMARY KEY,
    user_id bigint NOT NULL REFERENCES user_accounts(id) ON DELETE CASCADE,
    payload_json text NOT NULL,
    preset_id varchar(64) NOT NULL,
    is_default boolean NOT NULL DEFAULT false,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz,
    CONSTRAINT uq_user_presets_user_preset UNIQUE (user_id, preset_id)
);
CREATE INDEX IF NOT EXISTS ix_user_presets_user_id ON user_presets (user_id);

CREATE TABLE IF NOT EXISTS conversation_shared_links (
    id bigserial PRIMARY KEY,
    conversation_id bigint NOT NULL REFERENCES conversation_sessions(id) ON DELETE CASCADE,
    created_by bigint NOT NULL REFERENCES user_accounts(id) ON DELETE CASCADE,
    share_id varchar(64) NOT NULL UNIQUE,
    target_message_id varchar(64),
    snapshot_files boolean NOT NULL DEFAULT false,
    revision integer NOT NULL DEFAULT 1,
    active boolean NOT NULL DEFAULT true,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz
);
CREATE INDEX IF NOT EXISTS ix_conversation_shared_links_conversation_id
    ON conversation_shared_links (conversation_id);

CREATE TABLE IF NOT EXISTS file_assets (
    id bigserial PRIMARY KEY,
    project_id bigint REFERENCES project_definitions(id) ON DELETE SET NULL,
    uploaded_by bigint NOT NULL REFERENCES user_accounts(id) ON DELETE RESTRICT,
    object_key varchar(500) NOT NULL UNIQUE,
    filename varchar(255) NOT NULL,
    content_type varchar(120) NOT NULL,
    size_bytes integer NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz
);
ALTER TABLE file_assets ALTER COLUMN project_id DROP NOT NULL;
CREATE INDEX IF NOT EXISTS ix_file_assets_project_id ON file_assets (project_id);
