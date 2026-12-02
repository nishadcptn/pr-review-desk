# PR Reviewer as a server: the dashboard, gh, git and Claude Code in one image.
# See docs/server.md. Run it behind HTTPS with login on (PRR_AUTH=on).

FROM node:22-bookworm-slim AS dashboard
WORKDIR /src/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build


FROM python:3.13-slim-bookworm

# git, the GitHub CLI, and Node.js for Claude Code.
RUN apt-get update \
 && apt-get install -y --no-install-recommends ca-certificates curl git gnupg \
 && curl -fsSL https://cli.github.com/packages/githubcli-archive-keyring.gpg \
      -o /usr/share/keyrings/githubcli-archive-keyring.gpg \
 && echo "deb [arch=$(dpkg --print-architecture) signed-by=/usr/share/keyrings/githubcli-archive-keyring.gpg] https://cli.github.com/packages stable main" \
      > /etc/apt/sources.list.d/github-cli.list \
 && curl -fsSL https://deb.nodesource.com/setup_22.x | bash - \
 && apt-get install -y --no-install-recommends gh nodejs \
 && npm install -g @anthropic-ai/claude-code \
 && npm cache clean --force \
 && apt-get purge -y gnupg && apt-get autoremove -y && rm -rf /var/lib/apt/lists/*

RUN pip install --no-cache-dir uv \
 && useradd --create-home --uid 1000 app \
 && mkdir /data && chown app:app /data

WORKDIR /app
COPY pyproject.toml uv.lock README.md LICENSE ./
COPY app/ app/
RUN uv sync --frozen --no-dev --no-cache
COPY --from=dashboard /src/frontend/dist frontend/dist

USER app
# Claude Code keeps its login with the data, so it survives rebuilds.
ENV PRR_DATA_DIR=/data \
    CLAUDE_CONFIG_DIR=/data/claude \
    PRR_HOST=0.0.0.0 \
    PRR_PORT=8484 \
    PATH=/app/.venv/bin:$PATH
VOLUME /data
EXPOSE 8484
HEALTHCHECK --interval=30s --timeout=5s CMD curl -fsS http://127.0.0.1:8484/api/auth/config || exit 1
CMD ["pr-reviewer"]
