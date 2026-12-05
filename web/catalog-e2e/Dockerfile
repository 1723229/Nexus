# syntax=docker/dockerfile:1
ARG NEXUS_BASE
FROM ${NEXUS_BASE}
RUN mkdir -p /tmp/catalog-qa && npm install --no-audit --no-fund --prefix /tmp/catalog-qa/node @wrtnlabs/calculator-mcp@0.2.1 @modelcontextprotocol/server-memory@2.2.2 @modelcontextprotocol/server-filesystem@2.4.1 @modelcontextprotocol/server-sequential-thinking@2.2.0
RUN uv venv /tmp/catalog-qa/py && uv pip install --python /tmp/catalog-qa/py/bin/python mcp-server-time==2026.11.27 mcp-server-git==2026.11.27 mcp-server-fetch==2026.11.27 markitdown && uv pip install --python /tmp/catalog-qa/py/bin/python --no-deps markitdown-mcp==0.0.1a9
RUN uv venv /tmp/catalog-qa/sqlite && uv pip install --python /tmp/catalog-qa/sqlite/bin/python mcp-server-sqlite==2025.4.25 "mcp>=1.6,<2"
