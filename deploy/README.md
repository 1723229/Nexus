# Nexus deployment

Compose stack for one host: Postgres, Redis, the schema migration, the API, a taskiq worker and the scheduler.
The API and worker start one sandbox per conversation. The sandbox network and ownership label default to the Compose
project name. Run each stack from a separate data root and assign distinct host ports when running several on one host.
The deployment scripts check Docker for overlapping data mounts, sandbox networks and ownership labels before startup.
Retain an existing stack's data path and sandbox identity during an upgrade. For an older stack that used the previous
implicit defaults, record its live values as `SANDBOX_NETWORK` and `SANDBOX_DEPLOYMENT` in `.env` before upgrading.

`script/init.sh` gives each stack two /24 subnets (`NEXUS_INTERNAL_SUBNET`, `NEXUS_SANDBOX_SUBNET`) from `172.31.240.0` up that no Docker network on the host uses. This matters once machines other than the API host take part (runners, a registry): Docker sends every container's traffic for a subnet it owns to its own bridge, so a bridge that happens to cover such a machine, for example a default `172.27.0.0/16` over a LAN host at `172.27.1.18`, makes it unreachable from every container with `No route to host`. If the LAN uses `172.31.0.0/16`, set both variables by hand to a range it does not use.

## Layout

| Path | Purpose |
| --- | --- |
| `docker-compose.yml` | The stack |
| `.env.example` | Settings; `script/init.sh` copies it to `.env` and fills the keys |
| `script/init.sh` | Create `.env`, the data directories and their permissions; safe to repeat |
| `images/` | The Dockerfiles: `api/` (API, worker, scheduler) and `sandbox/` (one container per conversation) |
| `script/start.sh` | `init.sh`, build the sandbox image if missing, `docker compose up -d --build` |
| `script/stop.sh` | Stop the sandboxes and the stack, keeping data |
| `script/backup.sh` | Cold backup of `.env` and `data/` into one archive, then start again |
| `script/restore.sh` | Put a backup back, moving what was there aside |
| `script/upgrade.sh` | Back up, rebuild every image, migrate, start, wait for ready |
| `script/verify-ops.py` | Drive a running stack through the reaper, reconciler, cleanup and a scheduled run |
| `data/` | Everything the stack keeps (git-ignored): `postgres/`, `redis/`, `nexus/` |

## Start

```bash
./script/start.sh
```

The web client is served on `${WEB_BIND_ADDRESS:-127.0.0.1}:${WEB_PORT:-8080}` (nginx; it forwards `/api` and `/sockets` to the API, so browsers see one origin). The API itself listens only on `127.0.0.1:${API_PORT:-8000}`. Use a dedicated Docker host and restrict accounts to trusted users: sandbox code can use the credentials injected into its conversation, and the API controls that host's Docker daemon. Serve it over HTTPS before exposing the application: either set `NEXUS_DOMAIN` (see "HTTPS" below) or put your own TLS proxy in front of the web port and set `SESSION_SECURE_COOKIES=true`. Change `WEB_BIND_ADDRESS` only when a trusted proxy needs to reach another host interface. The build context is the repository root, so this directory has to stay inside the checkout.

The API reads the client address from the last `X-Forwarded-For` entry its trusted proxies added, and
`TRUSTED_PROXY_HOPS` (default 1, for the web service's nginx) says how many proxies that is. Per-IP limits and login
lockout key on it, so with 0 every user would share the web container's address and its budget. If you put another
proxy in front of the web port, set it to 2 and make that proxy append to `X-Forwarded-For` rather than replace it.

## Upgrade to private conversations and verified model routes

Run the upgrade from `deploy/` during a maintenance window. The migration retires project sandboxes with shared mounts and converts saved platform endpoints into model providers awaiting verification.

1. Put the external proxy in maintenance mode for both HTTP and WebSockets, drain in-flight requests, and close existing client connections. Pause any direct API clients on the host.
2. With the existing `.env`, Compose project name, deployment label and network, run the updated `./script/stop.sh`. It stops the web service, scheduler, worker and API, then stops this deployment's running sandboxes before taking the stack down. Drain any additional API, worker or scheduler replicas using the same database. Keep ingress closed throughout the upgrade.
3. Confirm no old application process or sandbox is still running. Use `docker compose ps --status running` and `docker ps --filter 'label=nexus.deployment=<existing SANDBOX_DEPLOYMENT>' --filter 'network=<existing SANDBOX_NETWORK>'` with the values from the stopped deployment. Back up `.env`, `data/` and any separately configured `NEXUS_DATA_DIR` while the stack is stopped. Retain these paths and the secret key for the new release.
4. Start the updated checkout with `bash script/upgrade.sh --no-backup` after completing the backup in step 3. The upgrade grants the platform group read access to saved conversation events and runs the database migration before starting the API, worker and scheduler. Check `docker compose ps -a` for a successful `migrate` exit, a healthy API, and running worker, scheduler and web services. `docker compose logs migrate` records the applied revision.
5. Sign in as an administrator, open Platform management from the avatar, validate a platform model and activate its route. Historical conversations created before routes were recorded retain their history. Start a new conversation to use the verified model. To roll back to the old model configuration, restore the pre-upgrade database and volume backup together.

   The upgrade shares existing event files. A conversation still resumes on its pinned image. If an old image writes new `0600` events, history falls back to a running engine. When the sandbox is stopped, the rebuilt default image runs a network-isolated permission helper that sees only that conversation's directory and repairs only event files. It does not start the conversation or grant access to metadata.
6. With two accounts in the same project, check that each sees only its own conversations. Open a new project-classified chat and inspect its sandbox mounts. If account memory is enabled, it uses `users/<owner_id>/memory`. Project selection only classifies the owner's chat. Restore external traffic after these checks pass.

## Manage Automations in chat

Taskiq checks Cron schedules every minute. PostgreSQL keeps the next deadline and the execution history. If more
than one batch is due, the worker records all due jobs in that pass. A missed interval is coalesced after a long
outage. Pausing a schedule cancels automatic runs still waiting to start. An explicit **Run now** is still available.
Each execution records its conversation and first message before sending it to the sandbox. When dispatch is interrupted,
the worker checks that conversation for the original message and can safely repeat the send.

New private, interactive chats can manage the signed-in user's Automations using the platform schedule MCP.
Compose sets `SANDBOX_PLATFORM_API_URL=http://api:8000` on the sandbox network. For a custom deployment, set
it to the API address reachable from the sandbox. Project chats and scheduled runs receive no personal schedule
tools. Moving a conversation revokes any scheduling access it was originally granted.

## Chat voice controls

The microphone next to Send records a draft. Click once to record and again to transcribe, or use Cancel to discard it. Recording requires microphone permission and a browser opened over HTTPS or localhost. The speaker below each completed text reply reads it aloud, including replies in reopened conversations.

Set `VOICE_ASR_ENABLED=true` and `VOICE_ASR_BASE_URL` for transcription. Set `VOICE_TTS_ENABLED=true` and `VOICE_TTS_BASE_URL` for playback. Add the matching `VOICE_ASR_API_KEY` and `VOICE_TTS_API_KEY` when the provider requires authentication, and choose the provider's model and voice in `deploy/.env`. Recreate the API service after changing these settings. Each disabled control explains the missing capability in its tooltip.

## HTTPS

Set `NEXUS_DOMAIN` in `.env` to the name this host answers to, point its DNS record here, open ports 80 and 443, and run
`./script/start.sh`. It starts a Caddy proxy that gets and renews the certificate itself and forwards to the web
service, WebSockets included. `script/init.sh` then sets what depends on HTTPS so they cannot disagree with it:
`FRONTEND_URL=https://<domain>` (the origin in verification and reset emails), `SESSION_SECURE_COOKIES=true`, and
`TRUSTED_PROXY_HOPS=2` (two proxies now sit in front of the API; with 1 every user would share one rate limit).
Certificates live in `data/caddy`, which is part of the backup. Without `NEXUS_DOMAIN` nothing changes and the proxy is not started.

If you already have a TLS proxy, leave `NEXUS_DOMAIN` unset, set those three yourself, and make your proxy append to
`X-Forwarded-For` and pass WebSocket upgrades with a long read timeout (the product holds a socket open for as long as a
conversation is on screen).

## Going back

`bash script/upgrade.sh` takes a backup before rebuilding the images. A migration may be irreversible. If the
upgraded API stays unavailable, read the logs and either fix forward or restore the backup.

```bash
sudo bash script/restore.sh backups/nexus-<time>.tar.gz
```

It must run as root, because it gives files back to the users that owned them. It moves the current `.env` and `data/`
into `restored-over-<time>/` instead of deleting them, so a wrong choice of backup loses nothing; remove that directory
once you have checked `/health/ready`, signed in and read a conversation's history. Restore with the images the
backup was made with: data written by a newer revision may not open in an older one.

## First administrator

Create the first administrator on the deployment host. This account manages the platform executor and default model route.

```bash
ADMIN_NAME="Admin" ADMIN_EMAIL=admin@example.com ADMIN_USERNAME=admin ADMIN_PASSWORD='...' ./script/create-admin.sh
```

The password has to meet the password policy. An account already registered with that email is never promoted.
Sign in and open **Platform management** from the avatar. In **Models**, add the platform provider, create its model route, run the native sandbox test and activate the verified route. In **Executors**, select the installed adapter and a compatible verified platform route. A member can configure and activate a personal model from **Personal settings → Models**, or explicitly switch back to the platform route.

## Account email

Nothing in this stack needs email to work: signing in does not wait for a verified address. What email is for is
verification and password-reset links, and without a working backend a person who forgets their password has no way back
in short of an administrator. The default `ENVIRONMENT=local` runs no production security validation, so the console
backend starts. Setting `ENVIRONMENT=production` turns the validation on (weak keys, debug, CORS, and when accounts
exist, a console email backend or a non-HTTPS `FRONTEND_URL` are all refused at startup), which is the right setting for
anything public; it then requires the SMTP settings below.

Set `FRONTEND_URL` to the public HTTPS origin so verification and password-reset links reach the Web app. For production, set `EMAIL_BACKEND=smtp`, `EMAIL_FROM`, and the `EMAIL_SMTP_*` settings in `.env` before starting the stack. The API and Taskiq worker use the same settings. The default `console` backend is for local development only: it writes email contents, including links, to logs instead of sending them.

## Data

All of it lives under `data/`; back that directory up with the stack stopped. `.env` holds `SECRET_KEY`, the
master key for sealed model keys, account secrets and session keys: back it up with the data, because changing
or losing it makes what was sealed unreadable. The API records which key the volume was written under
(`data/nexus/.secret-key-check`, a fingerprint, not the key) and refuses to start under a different one, so a lost or
regenerated key is reported at startup instead of surfacing later as failed conversations.

`data/nexus` is mounted into the API, the worker and every sandbox at the same absolute path, `NEXUS_DATA_DIR`.
The API starts sandboxes through the Docker socket, so the host's daemon reads each bind source: it has to be the
absolute host path, which `init.sh` writes into `.env`. If you move this directory, change `NEXUS_DATA_DIR` too.
`init.sh` restricts the `data/nexus` root to the deployment owner and Docker group. The API and worker use that group to reach it. The daemon mounts only the session directories and other explicitly selected data into a sandbox. Use a deployment account in the Docker group (or root), and make the parent paths traversable by the API container. A private parent such as `/root` is not a suitable deployment location.

### Changing SECRET_KEY

Everything an account or the administrator saved is sealed under keys derived from `SECRET_KEY`: model keys, MCP
secrets, accounts' saved secrets, and the secrets each conversation's engine stores. Changing it without moving them
makes every one unreadable. To change it on purpose:

1. `bash script/stop.sh`, then back up `.env` and `data/` (see below).
2. Generate the new key, for example `python3 -c "import secrets; print(secrets.token_hex(32))"`.
3. Run the move with both keys in the environment, so neither appears in a process list:
   `OLD_SECRET_KEY=... NEW_SECRET_KEY=... docker compose run --rm --no-deps --user root -w /app -e OLD_SECRET_KEY -e NEW_SECRET_KEY api python scripts/rotate_secret_key.py`.
   It runs as root because the files a sandbox wrote belong to the sandbox's user and are private to it; each file
   keeps its owner and mode.
   It opens everything with the old key and reseals it with the new one. If anything cannot be opened it changes
   nothing and says how many values and where; add `--leave-unreadable` to move the rest and leave those behind.
   It touches the database in one transaction and puts every file back if a write fails.
4. Put the new key in `.env` as `SECRET_KEY` and start the stack. Everybody is signed out, because sessions are
   signed with the key too.

A key that was lost rather than changed cannot be recovered. Each account then re-enters its saved model key in
Settings, and the administrator re-enters the default model key; until they do, starting a conversation answers with
a message that says so.

### Cold backup and restore

1. Run `bash script/stop.sh` and confirm the deployment and its sandboxes have stopped. This flushes writes from PostgreSQL, Redis and the agent runtime. Give separate deployments distinct `SANDBOX_NETWORK` and `SANDBOX_DEPLOYMENT` values.
2. Copy `.env` and the entire `DOCKER_VOLUME_DIRECTORY/data` in one backup. Use a tool that preserves numeric ownership and modes (such as `tar --numeric-owner` on Linux); keep the backup encrypted and access-restricted. Record the deployed image digests and retain the corresponding sandbox images or a way to retrieve them.
3. Restore onto a stopped deployment. Keep the original data aside until verification succeeds; do not extract on top of a live stack. Restore `.env` and its original `SECRET_KEY`, PostgreSQL data with a compatible major version, Redis data, and the Nexus volume at the same absolute `NEXUS_DATA_DIR`. Use the same host path for this procedure: persisted conversations can reference that path. Correct the local `DOCKER_GID` if the restored host differs.
4. Start the matching images, verify `/health/ready`, then sign in as a test account, reopen a preserved conversation, read its history and a workspace file, and use a previously saved credential without resetting it. Check that the scheduler and worker are healthy and process a test run. A successful restore must verify the workspace and decryption, not just that PostgreSQL starts.

## Notes

Build and deploy the API and sandbox images from the same source revision. For separate Python installations, install the
matching `sdk` and `tools` wheels together. The native task tracker in this revision imports `nexus.sdk_standalone`;
an older SDK wheel may carry the same upstream version number and lack that module.

After a sandbox profile builds, its engine probe has 120 seconds to start and exit. The API then requests forced removal. Docker daemon calls for creation, startup, failure logs and removal use the SDK's 60-second transport timeout per request. If removal fails, the profile build log includes the probe container ID for inspection after daemon connectivity returns.

- The API container has the Docker socket: whoever takes over the API controls the host's Docker.
- Keep `.env` with LF line endings.
