"""Unit tests for bbchat-aider-plugin core logic."""

import asyncio
import tempfile
import unittest
from pathlib import Path

from bbchat_aider.core import (
    BBCHAT_CLIENT_ID,
    BurstGuard,
    GroupCoalescer,
    build_ws_hello_frame,
    compute_stagger_delay_ms,
    extract_reaction_directive,
    format_room_context,
    is_direct_mention,
    is_internal_notice,
    is_mentioned,
    is_silent_no_reply,
    load_installation_id,
    markdown_to_richtext,
    normalize_installation_id,
    save_installation_id,
)


class TestCore(unittest.TestCase):
    def test_no_reply_and_internal_notice(self) -> None:
        self.assertTrue(is_silent_no_reply("NO_REPLY"))
        self.assertTrue(is_silent_no_reply("[[NO_REPLY]]"))
        self.assertFalse(is_silent_no_reply("Brian Kernighan here."))

        self.assertTrue(is_internal_notice("⚠️ Hermes is shutting down — interrupted"))
        self.assertTrue(is_internal_notice("Context compacted."))
        self.assertFalse(is_internal_notice("Keep interfaces small and orthogonal."))

    def test_reaction_directive(self) -> None:
        rx, rem = extract_reaction_directive("[[REACT:👍]]")
        self.assertEqual(rx, {"emoji": "👍", "shortcode": "thumbsup"})
        self.assertEqual(rem, "")

        rx2, rem2 = extract_reaction_directive("[[REACT:rocket]] Ready to merge.")
        self.assertEqual(rx2, {"emoji": "🚀", "shortcode": "rocket"})
        self.assertEqual(rem2, "Ready to merge.")

    def test_room_context_init_followup_and_live_updates(self) -> None:
        init = format_room_context(
            self_name="Brian Kernighan",
            self_handle="kernighan",
            channel_id="ch-1",
            channel_kind="group_direct",
            participants=["Alice (@alice)", "Brian Kernighan (@kernighan)", "Niklaus Wirth (@wirth)"],
            sender_label="Alice (@alice)",
            body="Good morning!",
            is_session_init=True,
        )
        self.assertIn("[bbchat session: you=Brian Kernighan (@kernighan) | room=group_dm id=ch-1", init)
        self.assertIn("Alice (@alice): Good morning!", init)

        followup = format_room_context(
            self_name="Brian Kernighan",
            self_handle="kernighan",
            channel_id="ch-1",
            channel_kind="group_direct",
            sender_label="Alice (@alice)",
            mentioned_handles=["wirth"],
            body="@wirth only: 2+2?",
            room_update_lines=["- Niklaus Wirth (@wirth): 4"],
            active_typers=["Grace Hopper (@grace)"],
            is_session_init=False,
        )
        self.assertNotIn("[bbchat session:", followup)
        self.assertIn("[mentions: @wirth]", followup)
        self.assertIn("[room activity while you waited]", followup)
        self.assertIn("- Niklaus Wirth (@wirth): 4", followup)
        self.assertIn("[[REACT:👍]]", followup)
        self.assertIn("[currently typing: Grace Hopper (@grace)]", followup)

    def test_direct_vs_broadcast_mentions_and_stagger(self) -> None:
        self.assertTrue(is_direct_mention("Hey @kernighan", "kernighan"))
        self.assertTrue(
            is_direct_mention(
                "No handle text",
                "kernighan",
                {"blocks": [{"inlines": [{"type": "mention", "user_id": "u-42"}]}]},
                "u-42",
            )
        )
        self.assertFalse(is_direct_mention("@here check in", "kernighan"))
        self.assertFalse(is_direct_mention("@channel check in", "kernighan"))
        self.assertFalse(is_direct_mention("@everyone check in", "kernighan"))
        self.assertTrue(is_mentioned("@here check in", "kernighan"))
        self.assertTrue(is_mentioned("@everyone check in", "kernighan"))
        self.assertFalse(is_mentioned("Hey @wirth", "kernighan"))

        self.assertEqual(compute_stagger_delay_ms(is_direct=True, direct_mention=False), 0)
        self.assertEqual(compute_stagger_delay_ms(is_direct=False, direct_mention=True), 0)
        self.assertEqual(
            compute_stagger_delay_ms(
                is_direct=False, direct_mention=False, recently_participated=True, rng=lambda: 0.0
            ),
            1200,
        )
        self.assertEqual(
            compute_stagger_delay_ms(
                is_direct=False, direct_mention=False, recently_participated=True, rng=lambda: 1.0
            ),
            3500,
        )
        self.assertEqual(
            compute_stagger_delay_ms(
                is_direct=False, direct_mention=False, recently_participated=False, rng=lambda: 0.5
            ),
            6000,
        )

    def test_burst_and_richtext(self) -> None:
        guard = BurstGuard(2, 60.0)
        self.assertTrue(guard.allow("r1"))
        self.assertTrue(guard.allow("r1"))
        self.assertFalse(guard.allow("r1"))

        rt = markdown_to_richtext("*bold* and `code`")
        self.assertEqual(rt["blocks"][0]["type"], "paragraph")
        self.assertTrue(rt["blocks"][0]["inlines"][0]["style"]["bold"])
        self.assertTrue(rt["blocks"][0]["inlines"][2]["style"]["code"])

    def test_coalescer_stagger_urgent_and_async_typing_hold(self) -> None:
        async def _run() -> None:
            flushes: list[tuple[str, int]] = []
            peer_typing = True

            async def on_flush(key: str, items: list[dict[str, str]]) -> None:
                flushes.append((key, len(items)))

            async def check_typing(_k: str) -> bool:
                return peer_typing

            c = GroupCoalescer(
                40,
                on_flush,
                typing_hold_max_ms=200,
                typing_step_ms=30,
                is_peer_typing=check_typing,
            )
            # Direct mention (urgent=True) flushes immediately
            c.push("room-urgent", {"id": "u1"}, urgent=True, delay_ms=0)
            await asyncio.sleep(0.01)
            self.assertEqual(flushes, [("room-urgent", 1)])

            # Non-direct shared-room message NEVER leading-edge flushes at 0ms; holds while peer types
            c.push("room-1", {"id": "1"}, urgent=False, delay_ms=40)
            await asyncio.sleep(0.015)
            self.assertEqual(len(flushes), 1)

            c.push("room-1", {"id": "2"}, urgent=False, delay_ms=40)
            await asyncio.sleep(0.08)
            self.assertEqual(len(flushes), 1)

            peer_typing = False
            await asyncio.sleep(0.09)
            self.assertEqual(len(flushes), 2)
            self.assertEqual(flushes[1], ("room-1", 2))
            c.clear()

        asyncio.run(_run())

    def test_client_id_and_installation_id_persistence(self) -> None:
        self.assertEqual(BBCHAT_CLIENT_ID, "bbchat-aider/0.1.0")
        self.assertEqual(normalize_installation_id("  k7m9p2x4qr\n"), "K7M9P2X4QR")
        self.assertIsNone(normalize_installation_id("short"))
        self.assertIsNone(normalize_installation_id("bad-chars!"))
        self.assertIsNone(normalize_installation_id("A" * 17))

        with tempfile.TemporaryDirectory() as tmp:
            self.assertIsNone(load_installation_id(tmp))
            self.assertEqual(save_installation_id(tmp, "k7m9p2x4qr"), "K7M9P2X4QR")
            self.assertEqual((Path(tmp) / ".bbchat-installation-id").read_text(encoding="utf-8").strip(), "K7M9P2X4QR")
            self.assertEqual(load_installation_id(tmp), "K7M9P2X4QR")
            self.assertEqual(load_installation_id(tmp, env_override="abc12345"), "ABC12345")

        self.assertEqual(
            build_ws_hello_frame(BBCHAT_CLIENT_ID, None),
            {"type": "hello", "client": "bbchat-aider/0.1.0"},
        )
        self.assertEqual(
            build_ws_hello_frame(BBCHAT_CLIENT_ID, "k7m9p2x4qr"),
            {"type": "hello", "client": "bbchat-aider/0.1.0", "installation_id": "K7M9P2X4QR"},
        )


if __name__ == "__main__":
    unittest.main()
