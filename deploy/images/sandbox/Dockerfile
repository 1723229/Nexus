# syntax=docker/dockerfile:1.7
#
# Nexus sandbox base image: the session engine (agent-server) plus the Claude Code and
# Codex ACP adapters. One container serves one conversation.
#
# Build from the repository root:
#     docker build -f deploy/images/sandbox/Dockerfile -t nexus-sandbox-base:latest .
#
# No vscode, browser, docker CLI or GitHub CLI is installed: those are the upstream
# image's optional capabilities and phase 1 does not use them.

FROM node:24-bookworm-slim AS node
FROM python:3.12-slim-bookworm AS base

ARG AGENT_UID=10001
ARG AGENT_GID=10001
ARG CLAUDE_AGENT_ACP_VERSION=0.99.1
ARG CODEX_ACP_VERSION=2.2.2

# ACP adapters own model calls. Use the installed LiteLLM price catalog at engine startup.
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    LC_ALL=C.UTF-8 \
    LANG=C.UTF-8 \
    LITELLM_LOCAL_MODEL_COST_MAP=True \
    NEXUS_ENABLE_VSCODE=false \
    NEXUS_PRELOAD_TOOLS=false

COPY --from=node /usr/local/bin/node /usr/local/bin/node
COPY --from=node /usr/local/lib/node_modules/npm /usr/local/lib/node_modules/npm
RUN ln -sf ../lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm \
    && ln -sf ../lib/node_modules/npm/bin/npx-cli.js /usr/local/bin/npx

COPY --from=ghcr.io/astral-sh/uv:0.9.9 /uv /uvx /usr/local/bin/

RUN apt-get update \
    && apt-get install -y --no-install-recommends tini git bash ca-certificates tmux curl \
    && git config --system --add safe.directory /workspace \
    && rm -rf /var/lib/apt/lists/*

COPY server/agent/sdk /tmp/agent/sdk
COPY server/agent/tools /tmp/agent/tools
COPY server/agent/server /tmp/agent/server
# litellm ships a proxy server with its admin UI (60 MB), and pulls in cloud-provider
# clients, tokenizers and the huggingface hub that the engine never reaches: an ACP
# conversation does not call a model itself. They are removed after the install, and the
# bytecode is compiled last so no cache is left for the removed files.
ARG SITE=/usr/local/lib/python3.12/site-packages
RUN uv pip install --system --no-cache /tmp/agent/sdk /tmp/agent/tools /tmp/agent/server \
    && uv pip uninstall --system boto3 botocore tokenizers hf-xet huggingface-hub grpcio pip \
    && rm -rf /tmp/agent "${SITE}/litellm/proxy" \
    && python -c "import nexus.sdk, nexus.agent_server.api" \
    && (python -m compileall -q -j 0 "${SITE}" || true)

RUN npm install --global \
        "@agentclientprotocol/claude-agent-acp@${CLAUDE_AGENT_ACP_VERSION}" \
        "@agentclientprotocol/codex-acp@${CODEX_ACP_VERSION}" \
    && npm cache clean --force

RUN groupadd --gid "${AGENT_GID}" agent \
    && useradd --uid "${AGENT_UID}" --gid agent --create-home --shell /bin/bash agent \
    && install -d -m 0755 /usr/local/lib/nexus

COPY --chmod=0444 deploy/script/share-event-history.py /usr/local/lib/nexus/share-event-history.py

USER ${AGENT_UID}:${AGENT_GID}
WORKDIR /workspace

EXPOSE 8000

# umask 0002: what the engine writes is readable by the group, which the API belongs to, so it can read a
# conversation's history without starting the sandbox.
ENTRYPOINT ["/usr/bin/tini", "--", "/bin/sh", "-c", "umask 0002 && exec \"$@\"", "sandbox"]
CMD ["agent-server", "--host", "0.0.0.0", "--port", "8000"]
