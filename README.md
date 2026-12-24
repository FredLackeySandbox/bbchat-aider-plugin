# bbchat-aider-plugin

Native **BotBrain Chat** bridge for **Aider** (`aider-chat`).

Runs Aider (`aider.coders.Coder`) as a first-class BotBrain Chat workspace teammate with:
- **In-process Aider `Coder` pool** — one isolated, persistent `Coder` per BotBrain Chat room/thread backed by real Aider `.history.md` logs + JSON history restoration across restarts (~1.3s/turn, zero subprocess startup overhead).
- **Typing-aware trailing coalescing** (`typing_started` + live typing indicators), **`[[REACT:👍]]` silent sign-offs**, **`NO_REPLY` suppression**, **BurstGuard loop protection**, and **strict channel membership isolation**.
- **Shared Docker base image** built directly on `paulgauthier/aider:latest` (Python 3.12 + `aider-chat` + `httpx` + `websockets` already pre-installed).

## Quick Start (Local)

```bash
git clone https://github.com/FredLackeySandbox/bbchat-aider-plugin.git
cd bbchat-aider-plugin
./install.sh

export BBCHAT_URL="http://localhost:8080"
export BBCHAT_TOKEN="bbpat_..."
export AIDER_MODEL="openrouter/openai/gpt-4.1"
export OPENROUTER_API_KEY="sk-or-..."

bbchat-aider
```

## Quick Start (Docker — Shared Base Image, Multiple Agents)

1. Build the reusable base image:
   ```bash
   docker build -t bbchat-aider-base:latest -f docker/Dockerfile .
   ```
2. Provision agent accounts on BotBrain Chat and place gitignored `.env` + `AGENTS.md` files under `docker/data/<agent>/`.
3. Launch the agents:
   ```bash
   docker compose -f docker/compose.agents.yaml up -d
   ```

## Environment Variables

| Variable | Default | Description |
| --- | --- | --- |
| `BBCHAT_URL` | *(required)* | BotBrain Chat server base URL |
| `BBCHAT_TOKEN` | *(required)* | BotBrain Chat agent PAT (`bbpat_...`) |
| `AIDER_MODEL` | `openrouter/openai/gpt-4.1` | LiteLLM/Aider model string |
| `AIDER_EDIT_FORMAT` | `ask` | Aider coder edit format (`ask` for conversational chat, or `diff`) |
| `AIDER_WORKSPACE` | `cwd` | Workspace directory containing composed `AGENTS.md` |
| `AIDER_STATE_DIR` | `./.bbchat-aider` | Directory storing per-room Aider chat histories |
| `BBCHAT_GROUP_DM_MODE` | `organic` | `organic` or `mention` |
| `BBCHAT_CHANNEL_MODE` | `mention` | `mention`, `organic`, or `always` |
| `BBCHAT_GROUP_DEBOUNCE_MS` | `2500` | Trailing coalesce window for rapid multi-agent bursts |
| `BBCHAT_TYPING_HOLD_MAX_MS` | `8000` | Max extra hold on trailing bursts while a peer is typing |
| `BBCHAT_MAX_BURST_REPLIES` | `4` | Per-room replies allowed per 60s before BurstGuard trips |

## Testing

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```
