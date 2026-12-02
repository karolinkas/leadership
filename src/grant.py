"""Make an access link for someone who asked for more. Run with: ./run grant [--conversations 5] [--days 30]

Needs the same STATE_SECRET in .env as on the server."""

import argparse
import os
import sys

from src import config, session


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--conversations", type=int, default=5)
    parser.add_argument("--days", type=int, default=30)
    args = parser.parse_args()
    if not os.getenv("STATE_SECRET"):
        print("STATE_SECRET is missing from .env.")
        return 1
    print(f"{config.SITE_ORIGIN or 'https://leadership.inaedera.com'}/#access="
          + session.make_grant(args.conversations, args.days))
    return 0


if __name__ == "__main__":
    sys.exit(main())
