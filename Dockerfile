# PR Review Desk as a server: the dashboard, gh and git, ready to run. See docs/server.md.
# Run it behind HTTPS with login on (PRR_AUTH=on).
#
# Claude Code is not included: it isn't open source, so it isn't redistributed here. The
# container installs it from npm on first start, into the data volume (docker-entrypoint.sh).

# Base images: Node.js LTS and the Python version the app is tested with. Dependabot proposes
# patch updates; moving to a new Node.js LTS or Python version is done by hand.
FROM node:26-bookworm-slim@sha256:c54438ba7af5c051f986abcbd084d07111a0c442343f3c27941806a4dddcb57c AS node-base
FROM ghcr.io/astral-sh/uv:0.13.13@sha256:b22461f453ec935bce4a4c3f81f6a0b108868936a28d19ba268187a561bb27af AS uv

# Node.js with a current npm: the npm bundled with Node 22 carries packages with known vulnerabilities.
FROM node-base AS node
ARG NPM_VERSION=11.21.3
RUN npm install --global "npm@${NPM_VERSION}" && npm cache clean --force
FROM node-base AS dashboard
WORKDIR /src/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build


FROM python:3.13-slim-bookworm@sha256:f0fa218d5b06f9b9235024fa061cde2cb141f726de52134471053d2d9b5324a3

# The GitHub CLI release to install. Its download is checked against the release's checksums.
ARG GH_VERSION=2.106.0

# Debian's security updates (the base image may not have them yet), git, certificates, and
# libatomic, which the Node.js binary copied below needs. pip and
# setuptools aren't needed (uv installs the app) and bundle packages with known vulnerabilities.
RUN apt-get update \
 && apt-get upgrade -y \
 && apt-get install -y --no-install-recommends ca-certificates curl git libatomic1 \
 && rm -rf /var/lib/apt/lists/* \
 && python -m pip uninstall -y pip setuptools 2>/dev/null || true

RUN arch="$(dpkg --print-architecture)" \
 && cd /tmp \
 && curl -fsSLO "https://github.com/cli/cli/releases/download/v${GH_VERSION}/gh_${GH_VERSION}_linux_${arch}.tar.gz" \
 && curl -fsSLO "https://github.com/cli/cli/releases/download/v${GH_VERSION}/gh_${GH_VERSION}_checksums.txt" \
 && grep " gh_${GH_VERSION}_linux_${arch}.tar.gz\$" "gh_${GH_VERSION}_checksums.txt" | sha256sum -c - \
 && tar -xzf "gh_${GH_VERSION}_linux_${arch}.tar.gz" \
 && mv "gh_${GH_VERSION}_linux_${arch}/bin/gh" /usr/local/bin/gh \
 && rm -rf /tmp/gh_*

# Node.js and npm, to install Claude Code on first start. Copied from the official image.
COPY --from=node /usr/local/bin/node /usr/local/bin/node
COPY --from=node /usr/local/lib/node_modules/npm /usr/local/lib/node_modules/npm
RUN ln -s ../lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm \
 && ln -s ../lib/node_modules/npm/bin/npx-cli.js /usr/local/bin/npx

COPY --from=uv /uv /usr/local/bin/uv

RUN useradd --create-home --uid 1000 app \
 && mkdir /data && chown app:app /data

WORKDIR /app
COPY pyproject.toml uv.lock README.md LICENSE ./
COPY app/ app/
RUN uv sync --frozen --no-dev --no-cache
COPY --from=dashboard /src/frontend/dist frontend/dist
COPY docker-entrypoint.sh /usr/local/bin/docker-entrypoint.sh

USER app
# Claude Code keeps its login with the data, so it survives upgrades.
ENV PRR_DATA_DIR=/data \
    CLAUDE_CONFIG_DIR=/data/claude \
    PRR_HOST=0.0.0.0 \
    PRR_PORT=8484 \
    PATH=/app/.venv/bin:$PATH
VOLUME /data
EXPOSE 8484
HEALTHCHECK --interval=30s --timeout=5s --start-period=180s CMD curl -fsS http://127.0.0.1:8484/api/auth/config || exit 1
ENTRYPOINT ["docker-entrypoint.sh"]
CMD ["pr-reviewer"]
