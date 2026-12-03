#!/bin/sh
# Installs Claude Code on first start, then runs the command (the PR Review Desk server by default).
#
# Claude Code isn't open source, so the image doesn't include it: it's installed from npm into the
# data volume the first time the container starts, and reused after that. Choose a version with
# CLAUDE_CODE_VERSION (default: 2.1.335). To skip this, set PRR_CLAUDE_BIN to your own claude.
set -e

if { [ "${PRR_REVIEW_PROVIDER:-claude}" = claude ] || [ "$PRR_REVIEW_VERIFY_PROVIDER" = claude ]; } && [ -z "$PRR_CLAUDE_BIN" ] && ! command -v claude >/dev/null 2>&1; then
  CLAUDE_VERSION=${CLAUDE_CODE_VERSION:-2.1.335}
  case "$CLAUDE_VERSION" in
    ""|*[!0-9.]*|.*|*.) echo "CLAUDE_CODE_VERSION must be an exact numeric version." >&2; exit 1 ;;
  esac
  CLAUDE_HOME="/data/claude-code/$CLAUDE_VERSION"
  if [ ! -x "$CLAUDE_HOME/bin/claude" ]; then
    echo "Installing Claude Code $CLAUDE_VERSION into $CLAUDE_HOME (first start only)..."
    if ! npm_config_update_notifier=false npm install --global --prefix "$CLAUDE_HOME" --no-fund --no-audit --loglevel=error \
        "@anthropic-ai/claude-code@$CLAUDE_VERSION"; then
      echo "Couldn't install Claude Code from npm. Check the container's internet access, or set PRR_CLAUDE_BIN." >&2
      exit 1
    fi
  fi
  PATH="$CLAUDE_HOME/bin:$PATH"
  export PATH
fi

exec "$@"
