"""BotBrain Chat protocol, formatting, and multi-participant convergence core for Aider."""

from __future__ import annotations

import asyncio
import json
import random
import re
import time
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

BBCHAT_CLIENT_ID = "bbchat-aider/0.1.0"
INSTALLATION_ID_FILENAME = ".bbchat-installation-id"
_INSTALLATION_ID_RE = re.compile(r"^[A-Za-z0-9]{6,16}$")

MAX_INLINE_MEMBERS = 20


def normalize_installation_id(raw: str | None) -> str | None:
    if not raw:
        return None
    cleaned = str(raw).strip().upper()
    return cleaned if _INSTALLATION_ID_RE.match(cleaned) else None


def load_installation_id(state_dir: str | Path, env_override: str | None = None) -> str | None:
    override = normalize_installation_id(env_override)
    if override:
        return override
    try:
        path = Path(state_dir) / INSTALLATION_ID_FILENAME
        if path.is_file():
            return normalize_installation_id(path.read_text(encoding="utf-8"))
    except Exception:
        pass
    return None


def save_installation_id(state_dir: str | Path, raw: str | None) -> str | None:
    norm = normalize_installation_id(raw)
    if not norm:
        return None
    try:
        root = Path(state_dir)
        root.mkdir(parents=True, exist_ok=True)
        (root / INSTALLATION_ID_FILENAME).write_text(f"{norm}\n", encoding="utf-8")
    except Exception:
        pass
    return norm


def build_ws_hello_frame(
    client_id: str = BBCHAT_CLIENT_ID,
    installation_id: str | None = None,
) -> dict[str, str]:
    frame: dict[str, str] = {"type": "hello", "client": client_id}
    norm = normalize_installation_id(installation_id)
    if norm:
        frame["installation_id"] = norm
    return frame

_NO_REPLY_RE = re.compile(
    r"^\s*(?:[`*_~]*)(?:\[\[\s*NO_REPLY\s*\]\]|\[\s*NO_REPLY\s*\]|NO_REPLY|<\s*no_reply\s*/?>|"
    r"\[\s*no\s+reply(?:\s+sent|\s+needed)?\s*\]|\(\s*no\s+reply(?:\s+sent|\s+needed)?\s*\)|"
    r"no\s+reply\s+needed\.?)(?:[`*_~]*)\s*$",
    re.IGNORECASE,
)

_REACT_DIRECTIVE_RE = re.compile(r"\[\[\s*REACT\s*:\s*([^\]]+?)\s*\]\]", re.IGNORECASE)

_EMOJI_TO_SHORTCODE: dict[str, str] = {
    "👍": "thumbsup",
    "👎": "thumbsdown",
    "✅": "white_check_mark",
    "🔥": "fire",
    "🎉": "tada",
    "❤️": "heart",
    "❤": "heart",
    "👀": "eyes",
    "🚀": "rocket",
    "🙌": "raised_hands",
    "💡": "bulb",
    "👏": "clap",
    "😄": "smile",
    "🤔": "thinking_face",
}

_SHORTCODE_TO_EMOJI: dict[str, str] = {sc: emoji for emoji, sc in _EMOJI_TO_SHORTCODE.items()}

_INTERNAL_NOTICE_PREFIXES = (
    "⚡ interrupting current task",
    "↪ redirected current run",
    "[interrupt:",
    "stopped before this turn started.",
    "operation interrupted: retrying empty response",
    "💾 self-improvement review",
    "⚠️ hermes is shutting down",
    "⚠ hermes is shutting down",
    "hermes is shutting down",
    "♻️ gateway online",
    "♻ gateway online",
    "gateway online —",
    "gateway online -",
    "gateway restarting",
    "gateway shutting down",
)

_EXACT_STATUS_PHRASES = (
    "compressing context",
    "context compacted",
    "context compressed",
    "unable to compact context",
    "failed to compact context",
    "compacting context",
    "compacting conversation",
    "compacting history",
    "compacting session",
    "compacting memory",
    "conversation compacted",
    "session compacted",
    "summarizing context",
    "summarizing conversation",
)

_PROVIDER_ERROR_PREFIXES = (
    "⚠️ error:",
    "⚠ error:",
    "❌ error:",
    "the model request failed.",
    "cannot reach the model provider",
    "failed to reach model provider",
    "model provider error",
    "provider error:",
    "upstream provider error",
    "llm request failed",
    "api request failed",
)

_INLINE_RE = re.compile(
    r"(`[^`\n]+`)|(\*\*[^*\n]+\*\*)|(\*[^*\n]+\*)|(~~[^~\n]+~~)|(~[^~\n]+~)|"
    r"((?<!\w)_[^_\n]+_(?!\w))|(\[([^\]]+)\]\((https?://[^)\s]+)\))"
)

_MENTION_RE = re.compile(r"(^|[\s(\[{\"'\.,;!?])@([a-zA-Z0-9._-]+)")


def clean_reply_text(raw: str | None) -> str:
    if not raw:
        return ""
    text = re.sub(r"<think>[\s\S]*?</think>", "", str(raw), flags=re.IGNORECASE).strip()
    if re.match(r"^`+\s*(\[\[)?NO_REPLY(\]\])?\s*`+$", text, re.IGNORECASE):
        text = text.replace("`", "").strip()
    return text


def extract_reaction_directive(raw: str | None) -> tuple[dict[str, str] | None, str]:
    cleaned = clean_reply_text(raw)
    if not cleaned:
        return None, ""
    reaction: dict[str, str] | None = None

    def _replace(match: re.Match[str]) -> str:
        nonlocal reaction
        if reaction is None:
            val = match.group(1).strip().strip(":")
            if val:
                if val in _EMOJI_TO_SHORTCODE:
                    reaction = {"emoji": val, "shortcode": _EMOJI_TO_SHORTCODE[val]}
                else:
                    sc = re.sub(r"\s+", "_", val.lower())
                    reaction = {"emoji": _SHORTCODE_TO_EMOJI.get(sc, "👍"), "shortcode": sc}
        return ""

    stripped = _REACT_DIRECTIVE_RE.sub(_replace, cleaned)
    stripped = re.sub(r"^`+\s*`+$", "", stripped).strip()
    return reaction, stripped


def is_silent_no_reply(raw: str | None) -> bool:
    cleaned = clean_reply_text(raw)
    if not cleaned:
        return True
    if _NO_REPLY_RE.match(cleaned):
        return True
    if re.match(r"^(\[\[)?NO_REPLY(\]\])?[\s.!?:—-]*$", cleaned, re.IGNORECASE):
        return True
    return False


def _line_is_status_notice(ln: str) -> bool:
    if any(ln.startswith(p) for p in _INTERNAL_NOTICE_PREFIXES):
        return True
    if any(ln.startswith(p) for p in _PROVIDER_ERROR_PREFIXES):
        return True
    for phrase in _EXACT_STATUS_PHRASES:
        if ln == phrase or (
            ln.startswith(phrase)
            and len(ln) > len(phrase)
            and ln[len(phrase)] in ".!:([—-"
        ):
            return True
    return False


def is_internal_notice(raw: str | None) -> bool:
    lines = [ln.strip().lower() for ln in str(raw or "").splitlines() if ln.strip()]
    if not lines:
        return False
    if any(lines[0].startswith(p) for p in _PROVIDER_ERROR_PREFIXES):
        return True
    return all(_line_is_status_notice(ln) for ln in lines)


def markdown_to_richtext(text: str) -> dict[str, Any]:
    def make_text(
        val: str,
        *,
        bold: bool = False,
        italic: bool = False,
        strike: bool = False,
        code: bool = False,
    ) -> dict[str, Any]:
        return {
            "type": "text",
            "text": val,
            "style": {
                "bold": bold,
                "italic": italic,
                "strike": strike,
                "code": code,
            },
        }

    def parse_inlines(line: str) -> list[dict[str, Any]]:
        nodes: list[dict[str, Any]] = []
        pos = 0
        for m in _INLINE_RE.finditer(line):
            idx = m.start()
            if idx > pos:
                nodes.append(make_text(line[pos:idx]))
            if m.group(1):
                nodes.append(make_text(m.group(1)[1:-1], code=True))
            elif m.group(2):
                nodes.append(make_text(m.group(2)[2:-2], bold=True))
            elif m.group(3):
                nodes.append(make_text(m.group(3)[1:-1], bold=True))
            elif m.group(4):
                nodes.append(make_text(m.group(4)[2:-2], strike=True))
            elif m.group(5):
                nodes.append(make_text(m.group(5)[1:-1], strike=True))
            elif m.group(6):
                nodes.append(make_text(m.group(6)[1:-1], italic=True))
            elif m.group(7):
                nodes.append({"type": "link", "url": m.group(9), "label": m.group(8)})
            pos = m.end()
        if pos < len(line):
            nodes.append(make_text(line[pos:]))
        if not nodes:
            nodes.append(make_text(""))
        return nodes

    lines = str(text or "").replace("\r\n", "\n").split("\n")
    blocks: list[dict[str, Any]] = []
    i = 0
    while i < len(lines):
        stripped = lines[i].strip()
        if not stripped:
            i += 1
            continue
        if stripped.startswith("```"):
            lang = stripped[3:].strip() or None
            code_lines: list[str] = []
            i += 1
            while i < len(lines) and not lines[i].strip().startswith("```"):
                code_lines.append(lines[i])
                i += 1
            if i < len(lines):
                i += 1
            blocks.append({"type": "code_block", "language": lang, "code": "\n".join(code_lines)})
            continue
        if stripped.startswith(">"):
            q_lines: list[str] = []
            while i < len(lines) and lines[i].strip().startswith(">"):
                q_lines.append(re.sub(r"^>\s?", "", lines[i].strip()))
                i += 1
            inlines: list[dict[str, Any]] = []
            for idx, ql in enumerate(q_lines):
                if idx > 0:
                    inlines.append({"type": "line_break"})
                inlines.extend(parse_inlines(ql))
            blocks.append({"type": "quote", "inlines": inlines})
            continue
        if re.match(r"^[-*•]\s+", stripped):
            items: list[list[dict[str, Any]]] = []
            while i < len(lines) and re.match(r"^[-*•]\s+", lines[i].strip()):
                items.append(parse_inlines(re.sub(r"^[-*•]\s+", "", lines[i].strip())))
                i += 1
            blocks.append({"type": "bullet_list", "items": items})
            continue
        ord_m = re.match(r"^(\d+)[.)]\s+", stripped)
        if ord_m:
            start = int(ord_m.group(1)) or 1
            items = []
            while i < len(lines) and re.match(r"^\d+[.)]\s+", lines[i].strip()):
                items.append(parse_inlines(re.sub(r"^\d+[.)]\s+", "", lines[i].strip())))
                i += 1
            blocks.append({"type": "ordered_list", "start": start, "items": items})
            continue
        head_m = re.match(r"^#{1,6}\s+(.+)$", stripped)
        if head_m:
            blocks.append({"type": "paragraph", "inlines": [make_text(head_m.group(1).strip(), bold=True)]})
            i += 1
            continue
        para_lines: list[str] = []
        while i < len(lines):
            cur = lines[i]
            cs = cur.strip()
            if (
                not cs
                or cs.startswith("```")
                or cs.startswith(">")
                or re.match(r"^[-*•]\s+", cs)
                or re.match(r"^\d+[.)]\s+", cs)
                or re.match(r"^#{1,6}\s+", cs)
            ):
                break
            para_lines.append(cur)
            i += 1
        inlines = []
        for idx, pl in enumerate(para_lines):
            if idx > 0:
                inlines.append({"type": "line_break"})
            inlines.extend(parse_inlines(pl))
        blocks.append({"type": "paragraph", "inlines": inlines})

    if not blocks:
        blocks.append({"type": "paragraph", "inlines": [make_text("")]})
    return {"blocks": blocks}


def extract_mentioned_handles(text: str | None) -> list[str]:
    seen: list[str] = []
    for m in _MENTION_RE.finditer(str(text or "")):
        h = m.group(2).lower()
        if h not in seen:
            seen.append(h)
    return seen


def is_direct_mention(
    text: str | None,
    self_handle: str,
    body_json: Any = None,
    self_user_id: str = "",
) -> bool:
    handles = extract_mentioned_handles(text)
    self_h = self_handle.lower()
    if self_h and self_h in handles:
        return True
    if self_user_id and body_json is not None:
        try:
            if f'"user_id":"{self_user_id}"' in json.dumps(body_json, separators=(",", ":")):
                return True
        except Exception:
            pass
    return False


def is_mentioned(
    text: str | None,
    self_handle: str,
    body_json: Any = None,
    self_user_id: str = "",
) -> bool:
    if is_direct_mention(text, self_handle, body_json, self_user_id):
        return True
    handles = extract_mentioned_handles(text)
    return "channel" in handles or "here" in handles or "everyone" in handles


def compute_stagger_delay_ms(
    *,
    is_direct: bool,
    direct_mention: bool,
    recently_participated: bool = False,
    min_ms: int = 2000,
    max_ms: int = 10_000,
    recent_min_ms: int = 1200,
    recent_max_ms: int = 3500,
    rng: Callable[[], float] | None = None,
) -> int:
    if is_direct or direct_mention:
        return 0
    r = (rng or random.random)()
    if recently_participated:
        lo = max(0, recent_min_ms)
        hi = max(lo, recent_max_ms)
        return int(round(lo + r * (hi - lo)))
    lo = max(0, min_ms)
    hi = max(lo, max_ms)
    return int(round(lo + r * (hi - lo)))


def format_room_id_label(channel_kind: str, channel_id: str, channel_name: str = "") -> str:
    kind = str(channel_kind or "public")
    id_part = f" id={channel_id}" if channel_id else ""
    if kind == "direct":
        return f"dm{id_part}"
    if kind == "group_direct":
        return f"group_dm{id_part}"
    slug = str(channel_name or "").lstrip("#").strip()
    if kind == "private":
        return f"{f'private:#{slug}' if slug else 'private'}{id_part}"
    return f"{f'#{slug}' if slug else kind}{id_part}"


def format_members_summary(participants: list[str], max_inline: int = MAX_INLINE_MEMBERS) -> str:
    unique = sorted({p.strip() for p in participants if p and p.strip()})
    if not unique:
        return ""
    if len(unique) > max_inline:
        return f"{len(unique)} members"
    return ", ".join(unique)


def format_room_context(
    *,
    self_name: str,
    self_handle: str,
    channel_id: str = "",
    channel_kind: str = "public",
    channel_name: str = "",
    participants: list[str] | None = None,
    sender_label: str = "",
    mentioned_handles: list[str] | None = None,
    thread_root_id: str | None = None,
    body: str = "",
    history_lines: list[str] | None = None,
    room_update_lines: list[str] | None = None,
    active_typers: list[str] | None = None,
    is_batch: bool = False,
    is_session_init: bool = True,
    members_updated: bool = False,
) -> str:
    lines: list[str] = []
    members_summary = format_members_summary(participants or [])

    if is_session_init:
        parts = [
            f"you={self_name} (@{self_handle})",
            f"room={format_room_id_label(channel_kind, channel_id, channel_name)}",
        ]
        if members_summary:
            parts.append(f"members={members_summary}")
        if thread_root_id:
            parts.append(f"thread={thread_root_id}")
        lines.append(f"[bbchat session: {' | '.join(parts)}]")
    elif members_updated and members_summary:
        lines.append(f"[bbchat members: {members_summary}]")

    if history_lines:
        lines.append("[recent room messages]")
        lines.extend(history_lines)
        lines.append("[new message(s)]")

    if mentioned_handles:
        lines.append(f"[mentions: {', '.join(f'@{h}' for h in mentioned_handles)}]")

    if is_batch:
        lines.append(body)
    else:
        lines.append(f"{sender_label}: {body}" if sender_label else body)

    if room_update_lines:
        lines.append("[room activity while you waited]")
        lines.extend(room_update_lines)
        lines.append(
            "[etiquette check: if a teammate already covered this, react with [[REACT:👍]] or output NO_REPLY instead of repeating them.]"
        )

    if active_typers:
        lines.append(f"[currently typing: {', '.join(active_typers)}]")

    return "\n".join(lines)


class BurstGuard:
    def __init__(self, max_replies: int = 4, window_sec: float = 60.0) -> None:
        self.max_replies = max_replies
        self.window_sec = window_sec
        self._timestamps: dict[str, list[float]] = {}

    def allow(self, room_key: str, now: float | None = None) -> bool:
        if self.max_replies <= 0:
            return True
        ts = time.monotonic() if now is None else now
        cutoff = ts - self.window_sec
        items = [t for t in self._timestamps.get(room_key, []) if t > cutoff]
        if len(items) >= self.max_replies:
            self._timestamps[room_key] = items
            return False
        items.append(ts)
        self._timestamps[room_key] = items
        return True

    def reset(self, room_key: str) -> None:
        self._timestamps.pop(room_key, None)


class GroupCoalescer:
    """Staggered, typing-aware & busy-aware async group coalescer."""

    def __init__(
        self,
        debounce_ms: int,
        on_flush: Callable[[str, list[Any]], Awaitable[None]],
        *,
        typing_hold_max_ms: int = 20_000,
        typing_step_ms: int = 4000,
        is_peer_typing: Callable[[str], bool | Awaitable[bool]] | None = None,
    ) -> None:
        self.debounce_sec = max(0, debounce_ms) / 1000.0
        self.on_flush = on_flush
        self.typing_hold_max_sec = max(self.debounce_sec, max(0, typing_hold_max_ms) / 1000.0)
        self.typing_step_sec = max(0.025, max(25, typing_step_ms) / 1000.0)
        self.is_peer_typing = is_peer_typing
        self._last_flush: dict[str, float] = {}
        self._buffers: dict[str, list[Any]] = {}
        self._first_buffered: dict[str, float] = {}
        self._tasks: dict[str, asyncio.Task[None]] = {}
        self._busy: set[str] = set()

    def mark_busy(self, key: str) -> None:
        self._busy.add(key)

    def mark_idle(self, key: str) -> None:
        self._busy.discard(key)
        self._last_flush[key] = time.monotonic()
        if self._buffers.get(key) and key not in self._tasks:
            self._schedule(key, self.debounce_sec)

    def push(
        self,
        key: str,
        item: Any,
        *,
        urgent: bool = False,
        delay_ms: int | None = None,
    ) -> None:
        if urgent and key not in self._busy and key not in self._tasks:
            self._last_flush[key] = time.monotonic()
            asyncio.create_task(self.on_flush(key, [item]))
            return
        if delay_ms == 0 and self.debounce_sec == 0 and key not in self._busy:
            self._last_flush[key] = time.monotonic()
            asyncio.create_task(self.on_flush(key, [item]))
            return

        now = time.monotonic()
        buf = self._buffers.setdefault(key, [])
        if not buf:
            self._first_buffered[key] = now
        buf.append(item)
        if key not in self._busy:
            if urgent:
                delay = min(0.25, self.debounce_sec)
            elif delay_ms is not None:
                delay = max(0.0, delay_ms / 1000.0)
            else:
                delay = self.debounce_sec
            self._schedule(key, delay)

    def _schedule(self, key: str, delay_sec: float) -> None:
        old = self._tasks.pop(key, None)
        if old and not old.done():
            old.cancel()

        async def _wait_and_flush() -> None:
            try:
                await asyncio.sleep(delay_sec)
                self._tasks.pop(key, None)
                if key in self._busy:
                    return
                items = self._buffers.get(key)
                if not items:
                    self._first_buffered.pop(key, None)
                    return
                waited = time.monotonic() - self._first_buffered.get(key, time.monotonic())
                peer_typing = False
                if self.is_peer_typing:
                    try:
                        res = self.is_peer_typing(key)
                        peer_typing = bool(await res if asyncio.iscoroutine(res) else res)
                    except Exception:
                        peer_typing = False
                if peer_typing and waited < self.typing_hold_max_sec:
                    remaining = self.typing_hold_max_sec - waited
                    jittered_step = self.typing_step_sec * (0.85 + random.random() * 0.4)
                    self._schedule(key, max(0.025, min(jittered_step, remaining)))
                    return
                batch = self._buffers.pop(key, [])
                self._first_buffered.pop(key, None)
                self._last_flush[key] = time.monotonic()
                await self.on_flush(key, batch)
            except asyncio.CancelledError:
                return

        self._tasks[key] = asyncio.create_task(_wait_and_flush())

    def clear(self) -> None:
        for task in self._tasks.values():
            task.cancel()
        self._tasks.clear()
        self._buffers.clear()
        self._first_buffered.clear()
        self._busy.clear()
