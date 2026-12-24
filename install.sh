#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

echo "Installing bbchat-aider-plugin from $SCRIPT_DIR..."
python3 -m pip install --editable "$SCRIPT_DIR"
echo "Done! Run 'bbchat-aider' with BBCHAT_URL, BBCHAT_TOKEN, and OPENROUTER_API_KEY (or provider key) set."
