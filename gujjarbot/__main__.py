import os
from pathlib import Path

from dotenv import load_dotenv

from .bot import GujjarBot
from .store import Store

ENV_FILE = Path(__file__).resolve().parent.parent / ".env"


def main() -> None:
    load_dotenv(ENV_FILE)
    token = os.environ.get("DISCORD_TOKEN", "").strip()
    if not token:
        raise SystemExit("DISCORD_TOKEN is missing from .env")
    store = Store(os.environ.get("DB_PATH") or "credibility.db")
    try:
        GujjarBot(store).run(token, root_logger=True)
    finally:
        store.close()


if __name__ == "__main__":
    main()
