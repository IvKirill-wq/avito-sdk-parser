import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock


@dataclass(frozen=True)
class Subscription:
    id: int
    user_id: int
    query: str
    region: str
    created_at: str
    active: bool
    warmed_up: bool


@dataclass(frozen=True)
class User:
    user_id: int
    username: str | None
    first_name: str | None
    first_seen: str
    last_seen: str


class SubscriptionStorage:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = Lock()
        self._connection = sqlite3.connect(
            self.path, check_same_thread=False, timeout=30
        )
        self._connection.row_factory = sqlite3.Row
        with self._lock, self._connection:
            self._connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS subscriptions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    query TEXT NOT NULL,
                    region TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    active INTEGER NOT NULL DEFAULT 1,
                    warmed_up INTEGER NOT NULL DEFAULT 0
                );
                CREATE INDEX IF NOT EXISTS idx_subscriptions_user_active
                    ON subscriptions(user_id, active);
                CREATE TABLE IF NOT EXISTS users (
                    user_id INTEGER PRIMARY KEY,
                    username TEXT,
                    first_name TEXT,
                    first_seen TEXT NOT NULL,
                    last_seen TEXT NOT NULL
                );
                """
            )
            now = datetime.now(timezone.utc).isoformat()
            self._connection.execute(
                """
                INSERT OR IGNORE INTO users (user_id, first_seen, last_seen)
                SELECT DISTINCT user_id, ?, ? FROM subscriptions
                """,
                (now, now),
            )
            columns = {
                row["name"]
                for row in self._connection.execute(
                    "PRAGMA table_info(subscriptions)"
                )
            }
            if "condition" in columns:
                self._connection.executescript(
                    """
                    CREATE TABLE subscriptions_migrated (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        user_id INTEGER NOT NULL,
                        query TEXT NOT NULL,
                        region TEXT NOT NULL,
                        created_at TEXT NOT NULL,
                        active INTEGER NOT NULL DEFAULT 1,
                        warmed_up INTEGER NOT NULL DEFAULT 0
                    );
                    INSERT INTO subscriptions_migrated
                        (id, user_id, query, region, created_at, active, warmed_up)
                    SELECT id, user_id, query, region, created_at, active, warmed_up
                    FROM subscriptions;
                    DROP TABLE subscriptions;
                    ALTER TABLE subscriptions_migrated RENAME TO subscriptions;
                    CREATE INDEX IF NOT EXISTS idx_subscriptions_user_active
                        ON subscriptions(user_id, active);
                    """
                )

    @staticmethod
    def _from_row(row: sqlite3.Row) -> Subscription:
        return Subscription(
            id=row["id"],
            user_id=row["user_id"],
            query=row["query"],
            region=row["region"],
            created_at=row["created_at"],
            active=bool(row["active"]),
            warmed_up=bool(row["warmed_up"]),
        )

    def add(self, user_id: int, query: str, region: str) -> int:
        with self._lock, self._connection:
            existing = self._connection.execute(
                """
                SELECT id FROM subscriptions
                WHERE user_id = ? AND query = ? AND region = ? AND active = 1
                """,
                (user_id, query, region),
            ).fetchone()
            if existing is not None:
                return existing["id"]

            cursor = self._connection.execute(
                """
                INSERT INTO subscriptions
                    (user_id, query, region, created_at)
                VALUES (?, ?, ?, ?)
                """,
                (
                    user_id,
                    query,
                    region,
                    datetime.now(timezone.utc).isoformat(),
                ),
            )
            return int(cursor.lastrowid)

    def list_by_user(self, user_id: int) -> list[Subscription]:
        with self._lock:
            rows = self._connection.execute(
                """
                SELECT * FROM subscriptions
                WHERE user_id = ? AND active = 1
                ORDER BY created_at DESC, id DESC
                """,
                (user_id,),
            ).fetchall()
        return [self._from_row(row) for row in rows]

    def list_all_active(self) -> list[Subscription]:
        with self._lock:
            rows = self._connection.execute(
                "SELECT * FROM subscriptions WHERE active = 1 ORDER BY id"
            ).fetchall()
        return [self._from_row(row) for row in rows]

    def delete(self, subscription_id: int, user_id: int) -> bool:
        with self._lock, self._connection:
            cursor = self._connection.execute(
                "DELETE FROM subscriptions WHERE id = ? AND user_id = ?",
                (subscription_id, user_id),
            )
            return cursor.rowcount > 0

    def set_active(
        self, subscription_id: int, active: bool, user_id: int | None = None
    ) -> bool:
        query = "UPDATE subscriptions SET active = ? WHERE id = ?"
        parameters: tuple[int, ...] = (int(active), subscription_id)
        if user_id is not None:
            query += " AND user_id = ?"
            parameters += (user_id,)
        with self._lock, self._connection:
            cursor = self._connection.execute(query, parameters)
            return cursor.rowcount > 0

    def mark_warmed_up(self, subscription_id: int) -> bool:
        with self._lock, self._connection:
            cursor = self._connection.execute(
                "UPDATE subscriptions SET warmed_up = 1 WHERE id = ?",
                (subscription_id,),
            )
            return cursor.rowcount > 0

    def touch_user(
        self,
        user_id: int,
        username: str | None = None,
        first_name: str | None = None,
    ) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with self._lock, self._connection:
            self._connection.execute(
                """
                INSERT INTO users (user_id, username, first_name, first_seen, last_seen)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(user_id) DO UPDATE SET
                    username = excluded.username,
                    first_name = excluded.first_name,
                    last_seen = excluded.last_seen
                """,
                (user_id, username, first_name, now, now),
            )

    def list_users(self) -> list[User]:
        with self._lock:
            rows = self._connection.execute(
                "SELECT * FROM users ORDER BY first_seen"
            ).fetchall()
        return [
            User(
                user_id=row["user_id"],
                username=row["username"],
                first_name=row["first_name"],
                first_seen=row["first_seen"],
                last_seen=row["last_seen"],
            )
            for row in rows
        ]

    def close(self) -> None:
        with self._lock:
            self._connection.close()
