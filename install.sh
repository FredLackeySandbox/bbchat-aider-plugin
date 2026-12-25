#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

echo "Installing bbchat-aider-plugin from $SCRIPT_DIR..."
python3 -m pip install --editable "$SCRIPT_DIR"
if [[ -f "$SCRIPT_DIR/skills/bbchat-etiquette/SKILL.md" ]]; then
  mkdir -p "${HOME}/.agents/skills/bbchat-etiquette"
  cp "$SCRIPT_DIR/skills/bbchat-etiquette/SKILL.md" "${HOME}/.agents/skills/bbchat-etiquette/SKILL.md"
fi
echo "Done! Run 'bbchat-aider' with BBCHAT_URL, BBCHAT_TOKEN, and OPENROUTER_API_KEY (or provider key) set."
