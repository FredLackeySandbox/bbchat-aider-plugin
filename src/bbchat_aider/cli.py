"""CLI entrypoint for `bbchat-aider`."""

from __future__ import annotations

import asyncio
import sys

from .bridge import load_config_from_env, run_bridge


def main() -> None:
    try:
        cfg = load_config_from_env()
        asyncio.run(run_bridge(cfg))
    except KeyboardInterrupt:
        pass
    except Exception as exc:
        print(f"bbchat-aider fatal error: {exc}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
