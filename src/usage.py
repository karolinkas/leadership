"""Beta limits: who has used their try, and what today has cost. No message text is stored."""

import sqlite3
import time
from pathlib import Path

from src import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS conversations (
  id TEXT PRIMARY KEY, started REAL, visitor TEXT, ip TEXT, grant_id TEXT, messages INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS spend (day TEXT PRIMARY KEY, usd REAL DEFAULT 0);
"""
BETA_USED = "You've used your beta try, thank you for testing! To keep going, please request more access."
BUSY = "The beta has reached its limit for today. Please come back tomorrow."


class Limit(Exception):
    def __init__(self, message: str, request_access: bool = False):
        super().__init__(message)
        self.request_access = request_access


class Usage:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, isolation_level=None, check_same_thread=False)
        self.db.executescript(SCHEMA)
        path.chmod(0o600)

    def _one(self, sql, *args):
        return self.db.execute(sql, args).fetchone()[0]

    def take_message(self, conversation: str, visitor: str, ip: str, grant: dict | None) -> None:
        """Count one message, or raise Limit. One transaction, so parallel requests cannot slip through."""
        self.db.execute("BEGIN IMMEDIATE")
        try:
            # Old visitor data is not needed once the window has passed.
            self.db.execute("DELETE FROM conversations WHERE started < ?",
                            (time.time() - config.KEEP_DAYS * 86400,))
            if self.spent_today() >= config.DAILY_BUDGET_USD:
                raise Limit(BUSY)
            row = self.db.execute("SELECT messages FROM conversations WHERE id = ?", (conversation,)).fetchone()
            if row is None:
                self._check_new(visitor, ip, grant)
                self.db.execute("INSERT INTO conversations VALUES (?,?,?,?,?,0)",
                                (conversation, time.time(), visitor, ip, grant["id"] if grant else None))
            elif row[0] >= config.MAX_MESSAGES:
                raise Limit(BETA_USED, True)
            self.db.execute("UPDATE conversations SET messages = messages + 1 WHERE id = ?", (conversation,))
            self.db.execute("COMMIT")
        except BaseException:
            self.db.execute("ROLLBACK")
            raise

    def _check_new(self, visitor: str, ip: str, grant: dict | None) -> None:
        if grant:
            if self._one("SELECT COUNT(*) FROM conversations WHERE grant_id = ?", grant["id"]) >= grant["n"]:
                raise Limit(BETA_USED, True)
            return
        if self._one("SELECT COUNT(*) FROM conversations WHERE visitor = ? AND grant_id IS NULL", visitor):
            raise Limit(BETA_USED, True)
        # Several people can share one connection (an office, a family), so this is looser.
        if self._one("SELECT COUNT(*) FROM conversations WHERE ip = ? AND grant_id IS NULL", ip) >= config.MAX_PER_IP:
            raise Limit(BETA_USED, True)

    def give_back(self, conversation: str) -> None:
        """A message that failed before costing anything does not count."""
        self.db.execute("UPDATE conversations SET messages = messages - 1 WHERE id = ? AND messages > 0", (conversation,))
        self.db.execute("DELETE FROM conversations WHERE id = ? AND messages = 0", (conversation,))

    def add_cost(self, usd: float) -> None:
        self.db.execute("INSERT INTO spend VALUES (?, ?) ON CONFLICT(day) DO UPDATE SET usd = usd + excluded.usd",
                        (time.strftime("%Y-%m-%d", time.gmtime()), usd))

    def spent_today(self) -> float:
        return self._one("SELECT COALESCE(SUM(usd), 0) FROM spend WHERE day = ?",
                         time.strftime("%Y-%m-%d", time.gmtime()))
