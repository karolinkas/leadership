"""Eval 2: the manager rates each idea 1-3. Appended to logs/ratings.csv."""

import csv
from pathlib import Path

from src import config, run_log

PATH = config.LOGS / "ratings.csv"
FLAG_BELOW = 2.0


def log_rating(session_id: str, item_id: str, kind: str, title: str, rating: int, path: Path = PATH) -> None:
    run_log.append_csv(path, {
        "timestamp": run_log.now(), "session_id": session_id, "item_id": item_id,
        "kind": kind, "title": "" if config.HOSTED else title, "rating": rating,
    })


def ratings(path: Path = PATH) -> dict[str, int]:
    """Latest rating per item, so changing your mind does not count twice."""
    if not path.exists():
        return {}
    with path.open(newline="", encoding="utf-8") as f:
        return {row["item_id"]: int(row["rating"]) for row in csv.DictReader(f)}
