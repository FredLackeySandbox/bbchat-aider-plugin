#!/usr/bin/env bash
set -euo pipefail

AGENT_ROOT="/agent-data"
WORKSPACE="${AIDER_WORKSPACE:-$AGENT_ROOT/workspace}"
STATE_DIR="${AIDER_STATE_DIR:-$AGENT_ROOT/aider-state}"

mkdir -p "$WORKSPACE" "$STATE_DIR"

# Compose workspace AGENTS.md from agent persona + canonical BotBrain Chat etiquette + Aider skill
{
  if [[ -f "$AGENT_ROOT/AGENTS.md" ]]; then
    cat "$AGENT_ROOT/AGENTS.md"
    printf "\n\n"
  fi
  if [[ -f "/opt/bbchat-aider/skills/bbchat-etiquette/SKILL.md" ]]; then
    cat /opt/bbchat-aider/skills/bbchat-etiquette/SKILL.md
    printf "\n\n"
  fi
  cat /opt/bbchat-aider/skills/bbchat-aider-skill/SKILL.md
} > "$WORKSPACE/AGENTS.md"

export AIDER_WORKSPACE="$WORKSPACE"
export AIDER_STATE_DIR="$STATE_DIR"
export PYTHONPATH="/opt/bbchat-aider/src:${PYTHONPATH:-}"

cd "$WORKSPACE"
exec /venv/bin/python3 -m bbchat_aider.cli
