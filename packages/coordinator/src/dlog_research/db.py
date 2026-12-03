from __future__ import annotations

import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

SCHEMA = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS contributors (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    handle TEXT NOT NULL UNIQUE COLLATE NOCASE,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS workers (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    token_hash TEXT NOT NULL UNIQUE,
    contributor_id INTEGER NOT NULL REFERENCES contributors(id),
    capabilities_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    last_seen REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS experiments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    parent_id INTEGER REFERENCES experiments(id),
    author_id INTEGER NOT NULL REFERENCES contributors(id),
    author_worker_id TEXT REFERENCES workers(id),
    verifier_worker_id TEXT REFERENCES workers(id),
    description TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL,
    public_metrics_json TEXT NOT NULL DEFAULT '{}',
    verification_metrics_json TEXT NOT NULL DEFAULT '{}',
    speedup REAL NOT NULL DEFAULT 1.0,
    reason TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    decided_at TEXT
);

CREATE TABLE IF NOT EXISTS campaigns (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    suite_id TEXT NOT NULL,
    champion_id INTEGER NOT NULL REFERENCES experiments(id),
    min_speedup REAL NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL CHECK (kind IN ('improve', 'verify')),
    status TEXT NOT NULL CHECK (status IN ('pending', 'leased', 'completed', 'failed')),
    experiment_id INTEGER REFERENCES experiments(id),
    parent_id INTEGER REFERENCES experiments(id),
    worker_id TEXT REFERENCES workers(id),
    payload_json TEXT NOT NULL,
    result_json TEXT NOT NULL DEFAULT '{}',
    attempts INTEGER NOT NULL DEFAULT 0,
    lease_expires REAL,
    created_at TEXT NOT NULL,
    completed_at TEXT
);

CREATE TABLE IF NOT EXISTS research_notes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    author_id INTEGER NOT NULL REFERENCES contributors(id),
    worker_id TEXT NOT NULL REFERENCES workers(id),
    topic TEXT NOT NULL,
    title TEXT NOT NULL,
    body TEXT NOT NULL,
    model TEXT NOT NULL,
    hardware TEXT NOT NULL,
    template TEXT NOT NULL,
    metrics_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_research_notes_topic ON research_notes(topic, id DESC);
CREATE INDEX IF NOT EXISTS idx_jobs_claim ON jobs(status, kind, lease_expires);
CREATE INDEX IF NOT EXISTS idx_experiments_author ON experiments(author_id, status);
CREATE INDEX IF NOT EXISTS idx_experiments_created ON experiments(id DESC);
"""


class Database:
    def __init__(self, path: str):
        if path != ":memory:":
            Path(path).expanduser().resolve().parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self._lock = threading.RLock()
        self._connection = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._connection.row_factory = sqlite3.Row
        self._connection.execute("PRAGMA foreign_keys = ON")
        self._connection.execute("PRAGMA busy_timeout = 5000")
        if path != ":memory:":
            self._connection.execute("PRAGMA journal_mode = WAL")
        with self._lock:
            self._connection.executescript(SCHEMA)

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            self._connection.execute("BEGIN IMMEDIATE")
            try:
                yield self._connection
            except Exception:
                self._connection.rollback()
                raise
            else:
                self._connection.commit()

    @contextmanager
    def read(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            yield self._connection

    def close(self) -> None:
        with self._lock:
            self._connection.close()
