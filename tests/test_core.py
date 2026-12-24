"""Unit tests for bbchat-aider-plugin core logic."""

import asyncio
import unittest

from bbchat_aider.core import (
    BurstGuard,
    GroupCoalescer,
    extract_reaction_directive,
    format_room_context,
    is_internal_notice,
    is_mentioned,
    is_silent_no_reply,
    markdown_to_richtext,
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

    def test_room_context_init_and_followup(self) -> None:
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
            is_session_init=False,
        )
        self.assertNotIn("[bbchat session:", followup)
        self.assertIn("[mentions: @wirth]", followup)

    def test_mentions_burst_and_richtext(self) -> None:
        self.assertTrue(is_mentioned("Hey @kernighan", "kernighan"))
        self.assertTrue(is_mentioned("@here check in", "kernighan"))
        self.assertFalse(is_mentioned("Hey @wirth", "kernighan"))

        guard = BurstGuard(2, 60.0)
        self.assertTrue(guard.allow("r1"))
        self.assertTrue(guard.allow("r1"))
        self.assertFalse(guard.allow("r1"))

        rt = markdown_to_richtext("*bold* and `code`")
        self.assertEqual(rt["blocks"][0]["type"], "paragraph")
        self.assertTrue(rt["blocks"][0]["inlines"][0]["style"]["bold"])
        self.assertTrue(rt["blocks"][0]["inlines"][2]["style"]["code"])

    def test_coalescer_leading_edge_and_typing_hold(self) -> None:
        async def _run() -> None:
            flushes: list[tuple[str, int]] = []
            peer_typing = True

            async def on_flush(key: str, items: list[dict[str, str]]) -> None:
                flushes.append((key, len(items)))

            c = GroupCoalescer(
                40,
                on_flush,
                typing_hold_max_ms=160,
                typing_step_ms=30,
                is_peer_typing=lambda _k: peer_typing,
            )
            c.push("room-1", {"id": "1"})
            await asyncio.sleep(0.01)
            self.assertEqual(len(flushes), 1)

            c.push("room-1", {"id": "2"})
            await asyncio.sleep(0.07)
            self.assertEqual(len(flushes), 1)
            peer_typing = False
            await asyncio.sleep(0.08)
            self.assertEqual(len(flushes), 2)
            c.clear()

        asyncio.run(_run())


if __name__ == "__main__":
    unittest.main()
