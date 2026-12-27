"""Local, per-item checkpoints for the analysis and new-recording workers."""

from __future__ import annotations

from contextlib import closing
import json
from pathlib import Path
import shutil
import sqlite3
import time


# Budget per decoded frame. The fastest profile also permits the normal
# six-thread decoder. All profiles still process only one analysis at a time.
PROFILES = {"low": .025, "balanced": .008, "performance": 0.}


def check_space(directory, export=False):
    """Leave room for the index, SQLite journals and the final MP4."""
    if shutil.disk_usage(directory).free < (256 if export else 128) * 1024**2:
        raise LowSpace("磁盘空间不足，请清理后重试。")


class LowSpace(OSError):
    pass


class Store:
    """Advance the cursor and record the outcome in a single transaction.

    Persist clip IDs, version stamps and task options, never executable work
    or file destinations. Every task resolves its source via the live index.
    """

    def __init__(self, directory, lane):
        self.path = Path(directory) / "queue.sqlite3"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.lane = lane
        with closing(self.connect()) as db:
            db.executescript("""
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS queues (
                    lane TEXT PRIMARY KEY, info TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS tasks (
                    lane TEXT, ticket TEXT, info TEXT NOT NULL, PRIMARY KEY(lane,ticket));
                CREATE TABLE IF NOT EXISTS completed (
                    id TEXT, mtime REAL, size INTEGER, PRIMARY KEY(id,mtime,size));
            """)

    def connect(self):
        return sqlite3.connect(self.path, timeout=5)

    def load(self):
        with closing(self.connect()) as db:
            meta = db.execute("SELECT info FROM queues WHERE lane=?", (self.lane,)).fetchone()
            rows = db.execute("SELECT ticket,info FROM tasks WHERE lane=? ORDER BY rowid", (self.lane,))
            return json.loads(meta[0]) if meta else {}, {k: json.loads(v) for k, v in rows}

    def receipts(self):
        with closing(self.connect()) as db:
            return set(db.execute("SELECT id,mtime,size FROM completed"))

    def save(self, meta, put=None, remove=(), reset=False, receipt=None):
        with closing(self.connect()) as db, db:
            db.execute("INSERT OR REPLACE INTO queues VALUES (?,?)", (self.lane, json.dumps(meta)))
            if reset:
                db.execute("DELETE FROM tasks WHERE lane=?", (self.lane,))
            elif remove:
                db.executemany("DELETE FROM tasks WHERE lane=? AND ticket=?",
                               ((self.lane, ticket) for ticket in remove))
            if put:
                db.executemany("""INSERT INTO tasks VALUES (?,?,?)
                    ON CONFLICT(lane,ticket) DO UPDATE SET info=excluded.info""",
                    ((self.lane, key, json.dumps(value)) for key, value in put.items()))
            if receipt:
                db.execute("INSERT OR IGNORE INTO completed VALUES (?,?,?)", receipt)


class Estimate:
    """Estimate remaining seconds from active time, excluding suspended time."""

    def __init__(self):
        self.rate = None
        self.start()

    def start(self):
        self.started = time.monotonic()
        self.suspended = None

    def pause(self, active):
        if active and self.suspended is None:
            self.suspended = time.monotonic()
        elif not active and self.suspended is not None:
            self.started += time.monotonic() - self.suspended
            self.suspended = None

    def elapsed(self):
        return (self.suspended or time.monotonic()) - self.started

    def finish(self, weight):
        elapsed = self.elapsed()
        if elapsed > .05:
            sample = elapsed / max(1., weight)
            self.rate = sample if self.rate is None else .7*self.rate + .3*sample

    def seconds(self, remaining, current, progress):
        rate = self.rate
        if current and progress >= .04 and self.elapsed() > .25:
            active = self.elapsed() / (progress * current)
            rate = active if rate is None else (active + rate) / 2
        if rate is None or remaining <= 0:
            return None
        return max(1, round(rate * max(0., remaining - current*progress)))
