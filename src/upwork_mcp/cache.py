"""Local SQLite cache for scraped Upwork data.

Browser scraping is slow and Upwork rate-limits/flags automated traffic, so
read-only tool results are cached here with a per-entity-type TTL. Mutating
actions (submit/withdraw proposal, send message) are never cached and instead
invalidate the relevant entity types on success.
"""

import json
import sqlite3
import time
from pathlib import Path

from .utils.config import CACHE_DIR

DB_PATH = CACHE_DIR / "cache.db"

_SINGLETON_KEY = "singleton"

# Seconds each entity type is considered fresh before a live re-scrape is needed.
TTL_SECONDS = {
    "profile": 900,
    "connects": 900,
    "profile_stats": 900,
    "proposals": 300,
    "proposal_details": 1800,
    "contracts": 900,
    "contract_details": 1800,
    "work_diary": 900,
    "messages": 120,
    "conversation": 120,
    "unread_count": 60,
    "job_details": 1800,
}


def _connect() -> sqlite3.Connection:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS cache_entries (
            entity_type TEXT NOT NULL,
            entity_key TEXT NOT NULL,
            data TEXT NOT NULL,
            fetched_at REAL NOT NULL,
            PRIMARY KEY (entity_type, entity_key)
        )
        """
    )
    return conn


def get_cached(entity_type: str, entity_key: str = _SINGLETON_KEY):
    """Return cached data for (entity_type, entity_key) if present and fresh, else None."""
    ttl = TTL_SECONDS.get(entity_type, 300)
    with _connect() as conn:
        row = conn.execute(
            "SELECT data, fetched_at FROM cache_entries WHERE entity_type = ? AND entity_key = ?",
            (entity_type, entity_key),
        ).fetchone()
    if not row:
        return None
    data, fetched_at = row
    if time.time() - fetched_at > ttl:
        return None
    return json.loads(data)


def set_cached(entity_type: str, data, entity_key: str = _SINGLETON_KEY) -> None:
    """Store data for (entity_type, entity_key), overwriting any existing entry."""
    with _connect() as conn:
        conn.execute(
            """
            INSERT INTO cache_entries (entity_type, entity_key, data, fetched_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT (entity_type, entity_key)
            DO UPDATE SET data = excluded.data, fetched_at = excluded.fetched_at
            """,
            (entity_type, entity_key, json.dumps(data), time.time()),
        )


def invalidate(entity_type: str, entity_key: str | None = None) -> None:
    """Drop cached entries for an entity type, optionally scoped to one key."""
    with _connect() as conn:
        if entity_key is None:
            conn.execute("DELETE FROM cache_entries WHERE entity_type = ?", (entity_type,))
        else:
            conn.execute(
                "DELETE FROM cache_entries WHERE entity_type = ? AND entity_key = ?",
                (entity_type, entity_key),
            )
