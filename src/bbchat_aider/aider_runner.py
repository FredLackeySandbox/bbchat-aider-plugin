"""Native per-room Aider (`aider.coders.Coder`) runner with persistent chat history."""

from __future__ import annotations

import asyncio
import hashlib
import json
from pathlib import Path
from typing import Any


class AiderRoomRunner:
    """Manages one isolated `aider.coders.Coder` session per BotBrain Chat room/thread."""

    def __init__(
        self,
        *,
        model_name: str = "openrouter/openai/gpt-4.1",
        workspace_dir: str = ".",
        state_dir: str = "./aider-state",
        system_prompt: str = "",
        edit_format: str = "ask",
        max_history_messages: int = 40,
    ) -> None:
        self.model_name = model_name
        self.workspace_dir = Path(workspace_dir).resolve()
        self.state_dir = Path(state_dir).resolve()
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self.system_prompt = system_prompt.strip()
        self.edit_format = edit_format
        self.max_history_messages = max(4, max_history_messages)

        self._coders: dict[str, Any] = {}
        self._locks: dict[str, asyncio.Lock] = {}

    def verify_runtime(self) -> str:
        import aider

        return str(getattr(aider, "__version__", "unknown"))

    def _room_slug(self, room_key: str) -> str:
        return hashlib.sha256(room_key.encode("utf-8")).hexdigest()[:16]

    def _history_json_path(self, room_key: str) -> Path:
        return self.state_dir / f"room-{self._room_slug(room_key)}.json"

    def _create_coder(self, room_key: str) -> Any:
        from aider.coders import Coder
        from aider.io import InputOutput
        from aider.models import Model

        slug = self._room_slug(room_key)
        io = InputOutput(
            yes=True,
            pretty=False,
            chat_history_file=str(self.state_dir / f"room-{slug}.history.md"),
            input_history_file=str(self.state_dir / f"room-{slug}.input.hist"),
        )
        model = Model(self.model_name)
        coder = Coder.create(
            main_model=model,
            edit_format=self.edit_format,
            io=io,
            use_git=False,
            auto_commits=False,
            detect_urls=False,
            stream=False,
            suggest_shell_commands=False,
            map_tokens=0,
        )
        if self.system_prompt:
            coder.gpt_prompts.main_system = self.system_prompt
        coder.gpt_prompts.example_messages = []
        coder.gpt_prompts.system_reminder = ""

        # Restore persisted turns across container restarts
        hist_path = self._history_json_path(room_key)
        if hist_path.exists():
            try:
                saved = json.loads(hist_path.read_text(encoding="utf-8"))
                if isinstance(saved, list):
                    coder.done_messages = [
                        {"role": str(m["role"]), "content": str(m["content"])}
                        for m in saved[-self.max_history_messages :]
                        if isinstance(m, dict) and m.get("role") in ("user", "assistant")
                    ]
            except Exception:
                pass
        return coder

    def _save_messages(self, room_key: str, coder: Any) -> None:
        all_msgs = list(getattr(coder, "done_messages", []) or []) + list(
            getattr(coder, "cur_messages", []) or []
        )
        trimmed = [
            {"role": str(m["role"]), "content": str(m["content"])}
            for m in all_msgs[-self.max_history_messages :]
            if isinstance(m, dict) and m.get("role") in ("user", "assistant")
        ]
        if len(all_msgs) > self.max_history_messages:
            coder.done_messages = trimmed
            coder.cur_messages = []
        self._history_json_path(room_key).write_text(
            json.dumps(trimmed, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

    def _run_sync(self, room_key: str, prompt_text: str) -> tuple[str, str]:
        coder = self._coders.get(room_key)
        if coder is None:
            coder = self._create_coder(room_key)
            self._coders[room_key] = coder
        reply = coder.run(with_message=prompt_text) or ""
        self._save_messages(room_key, coder)
        return self._room_slug(room_key), str(reply).strip()

    async def prompt_room(self, room_key: str, prompt_text: str) -> tuple[str, str]:
        lock = self._locks.setdefault(room_key, asyncio.Lock())
        async with lock:
            return await asyncio.to_thread(self._run_sync, room_key, prompt_text)
