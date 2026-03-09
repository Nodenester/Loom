"""Time-indexed vector store. The core of Loom.

Every piece of information = (embedding, timestamp, source, raw_text).
No labels. No categories. Just vectors and time.
"""

import sqlite3
import time
import numpy as np
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional
from dataclasses import dataclass


@dataclass
class Event:
    """A single piece of information at a point in time."""
    timestamp: datetime
    source: str
    text: str
    embedding: np.ndarray
    id: Optional[int] = None


@dataclass
class QueryResult:
    """Result from a nearest-neighbor search."""
    event: Event
    distance: float


class LoomStore:
    """Time-indexed vector store using SQLite + numpy.

    Simple and local. Stores embeddings as binary blobs alongside metadata.
    For the prototype, this is all we need. Can swap for LanceDB later if
    we need to scale to billions of vectors.
    """

    def __init__(self, db_path: str = "data/loom.db", dim: int = 768):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.dim = dim
        self.conn = sqlite3.connect(str(self.db_path), timeout=300)
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA busy_timeout=120000")
        self.conn.execute("PRAGMA synchronous=NORMAL")
        self.conn.execute("PRAGMA wal_autocheckpoint=500")  # checkpoint every 500 pages (~2MB)
        self._create_tables()
        self._commit_count = 0

    def _create_tables(self):
        self.conn.execute("""
            CREATE TABLE IF NOT EXISTS events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT NOT NULL,
                source TEXT NOT NULL,
                text TEXT NOT NULL,
                embedding BLOB NOT NULL
            )
        """)
        self.conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_timestamp ON events(timestamp)
        """)
        self.conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_source ON events(source)
        """)
        try:
            self.conn.execute("""
                CREATE UNIQUE INDEX IF NOT EXISTS idx_dedup
                ON events(timestamp, source, substr(text, 1, 200))
            """)
        except Exception:
            # Existing data has duplicates — dedup index can't be created yet.
            # INSERT OR IGNORE still works without the index (just slower dedup).
            pass
        self.conn.commit()

    def add(self, event: Event):
        """Store a single event."""
        self.conn.execute(
            "INSERT INTO events (timestamp, source, text, embedding) VALUES (?, ?, ?, ?)",
            (
                event.timestamp.strftime("%Y-%m-%d %H:%M:%S"),
                event.source,
                event.text,
                event.embedding.astype(np.float32).tobytes(),
            ),
        )

    def add_batch(self, events: list[Event]):
        """Store many events at once. Retries on database lock."""
        rows = [
            (
                e.timestamp.strftime("%Y-%m-%d %H:%M:%S"),
                e.source,
                e.text,
                e.embedding.astype(np.float32).tobytes(),
            )
            for e in events
        ]
        for attempt in range(10):
            try:
                self.conn.executemany(
                    "INSERT OR IGNORE INTO events (timestamp, source, text, embedding) VALUES (?, ?, ?, ?)",
                    rows,
                )
                self.conn.commit()
                self._commit_count += 1
                if self._commit_count % 50 == 0:
                    try:
                        self.conn.execute("PRAGMA wal_checkpoint(PASSIVE)")
                    except Exception:
                        pass
                return
            except sqlite3.OperationalError as e:
                if "locked" in str(e) and attempt < 9:
                    wait = min(2 ** attempt, 30)  # 1,2,4,8,16,30,30,30,30 sec
                    print(f"    DB locked, retry {attempt+1}/10 in {wait}s...")
                    time.sleep(wait)
                    continue
                raise

    def get_embeddings_in_range(
        self, start: datetime, end: datetime, source: Optional[str] = None
    ) -> tuple[np.ndarray, list[dict]]:
        """Get all embeddings in a time range. Returns (embeddings_array, metadata_list)."""
        query = "SELECT id, timestamp, source, text, embedding FROM events WHERE timestamp >= ? AND timestamp < ?"
        params = [start.strftime("%Y-%m-%d %H:%M:%S"), end.strftime("%Y-%m-%d %H:%M:%S")]

        if source:
            query += " AND source = ?"
            params.append(source)

        rows = self.conn.execute(query, params).fetchall()

        if not rows:
            return np.array([]).reshape(0, self.dim), []

        embeddings = np.array(
            [np.frombuffer(row[4], dtype=np.float32) for row in rows]
        )
        metadata = [
            {"id": row[0], "timestamp": row[1], "source": row[2], "text": row[3]}
            for row in rows
        ]
        return embeddings, metadata

    def nearest(
        self,
        query_vec: np.ndarray,
        start: Optional[datetime] = None,
        end: Optional[datetime] = None,
        top_k: int = 20,
    ) -> list[QueryResult]:
        """Find nearest neighbors to a query vector, optionally within a time range."""
        if start and end:
            embeddings, metadata = self.get_embeddings_in_range(start, end)
        else:
            # Get everything (careful with large DBs)
            rows = self.conn.execute(
                "SELECT id, timestamp, source, text, embedding FROM events"
            ).fetchall()
            embeddings = np.array(
                [np.frombuffer(row[4], dtype=np.float32) for row in rows]
            )
            metadata = [
                {"id": row[0], "timestamp": row[1], "source": row[2], "text": row[3]}
                for row in rows
            ]

        if len(embeddings) == 0:
            return []

        # Cosine similarity (embeddings are normalized)
        sims = embeddings @ query_vec
        top_indices = np.argsort(sims)[::-1][:top_k]

        results = []
        for idx in top_indices:
            meta = metadata[idx]
            event = Event(
                id=meta["id"],
                timestamp=datetime.strptime(meta["timestamp"], "%Y-%m-%d %H:%M:%S"),
                source=meta["source"],
                text=meta["text"],
                embedding=embeddings[idx],
            )
            results.append(QueryResult(event=event, distance=1.0 - sims[idx]))
        return results

    def count(self) -> int:
        """Total number of events stored."""
        return self.conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]

    def time_range(self) -> tuple[Optional[str], Optional[str]]:
        """Earliest and latest timestamps in the store."""
        row = self.conn.execute(
            "SELECT MIN(timestamp), MAX(timestamp) FROM events"
        ).fetchone()
        return row[0], row[1]
