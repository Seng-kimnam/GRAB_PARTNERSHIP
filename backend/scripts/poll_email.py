"""For your own computer: read the proposals mailbox. Stop it with Ctrl+C.

    cd backend
    .venv/bin/python -m scripts.poll_email --from me@example.com    only new mail from this address. Best for a test
    .venv/bin/python -m scripts.poll_email                          all new mail, from 2 minutes ago
    .venv/bin/python -m scripts.poll_email --minutes 10             from 10 minutes ago
    .venv/bin/python -m scripts.poll_email --all                    every unread mail of the last 2 days. Only for a mailbox just for proposals

It does not matter if you opened the mail in Gmail already. Older mails are not opened, not answered and stay unread.
"""
import argparse
from datetime import datetime, timedelta
import logging
import time

from app.channels import email_flow
from app.services import mailbox


def options(words: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--minutes", type=int, default=2, help="start this many minutes ago (2)")
    parser.add_argument("--from", dest="sender", help="only mail from this address")
    parser.add_argument("--every", type=int, default=15, help="seconds between two looks (15)")
    parser.add_argument("--all", action="store_true", help="every unread mail of the last 2 days")
    return parser.parse_args(words)


def start_time(chosen: argparse.Namespace) -> datetime | None:
    """It stays the same while the script runs, so no new mail is missed."""
    return None if chosen.all else datetime.now().astimezone() - timedelta(minutes=max(chosen.minutes, 0))


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    chosen = options()
    if not mailbox.is_on():
        raise SystemExit("Set EMAIL_ADDRESS and EMAIL_PASSWORD in backend/.env first")
    since, handled = start_time(chosen), set()
    print(f"Reading {'ALL unread mail of the last 2 days' if since is None else 'mail from ' + since.strftime('%H:%M') + ' on'}"
          f"{', only from ' + chosen.sender if chosen.sender else ''}. Stop with Ctrl+C.", flush=True)
    try:
        while True:
            logging.info("mails handled: %s", email_flow.poll(since, chosen.sender, handled))
            time.sleep(max(chosen.every, 5))
    except KeyboardInterrupt:
        print("Stopped.")
