"""Signal bot - Telegram live smoke test (explicit owner step, never automatic).

Sends exactly one fixed message ("... smoke test. This is NOT a trading signal ...") to each
destination of TELEGRAM_CHAT_IDS with TELEGRAM_BOT_TOKEN from `.env`, through the runtime
transport (configs/notify.yaml). One attempt per destination, no retry; no Signal, no ledger, no
delivery store, no strategy state is created or changed. The token and chat ids are never printed.

Refuses (exit 2, nothing sent) when the configuration or the secrets are invalid, when
telegram.enabled is false (the repository default) or without --confirm. Exit 0 = every
destination confirmed DELIVERED, exit 1 = at least one was not.

Usage:
    python scripts/13_telegram_smoke_test.py             # checks only, refuses to send
    python scripts/13_telegram_smoke_test.py --confirm   # sends the test message
"""

from __future__ import annotations

import sys

from gold_forecast.config import load_env
from gold_forecast.notify.smoke import cli


def main(argv: list[str] | None = None) -> int:
    load_env()
    return cli(argv, out=sys.stdout)


if __name__ == "__main__":
    sys.exit(main())
