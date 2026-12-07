"""Where the phone app keeps accounts and calls (already encrypted by the callers).

With a database (DATABASE_URL, Postgres) everything lives there, so a server that restarts, sleeps or is redeployed (Render's free plan has no
disk) never loses people's accounts or call notes. Without one, plain files in a folder are used, which is fine on a PC or a server with a disk.
"""
from __future__ import annotations

import logging
import os
import threading
import time
from pathlib import Path

logger = logging.getLogger("pr_assistant.storage")


class FileStorage:
    def __init__(self, directory: str | Path) -> None:
        self.dir = Path(directory)
        self.dir.mkdir(parents=True, exist_ok=True)
        self._write_lock = threading.RLock()  # reads and writes can now come from several threads at once (Windows refuses to replace a file that is being read)

    def _p(self, key: str) -> Path:
        p = (self.dir / key).resolve()
        if self.dir.resolve() not in p.parents:  # keys are made by this app, but never let one leave the folder
            raise KeyError(key)
        return p

    def get(self, key: str) -> bytes | None:
        with self._write_lock:
            try:
                return self._p(key).read_bytes()
            except OSError:
                return None

    def put(self, key: str, data: bytes) -> None:
        p = self._p(key)
        p.parent.mkdir(parents=True, exist_ok=True)
        with self._write_lock:
            tmp = p.with_name(f"{p.name}.{threading.get_ident()}.tmp")
            tmp.write_bytes(data)
            os.replace(tmp, p)

    def delete(self, key: str) -> bool:
        p = self._p(key)
        with self._write_lock:
            if p.is_file():
                p.unlink()
                return True
            return False

    def keys(self, prefix: str) -> list[str]:
        base = self._p(prefix.rstrip("/")) if prefix.rstrip("/") else self.dir
        if not base.is_dir():
            return []
        return [f.relative_to(self.dir).as_posix() for f in base.rglob("*") if f.is_file() and not f.name.endswith(".tmp")]

    def items(self, prefix: str, suffix: str = "") -> list[tuple[str, bytes]]:
        out = []
        for k in self.keys(prefix):
            if suffix and not k.endswith(suffix):
                continue
            data = self.get(k)
            if data is not None:
                out.append((k, data))
        return out

    def prune(self, prefix: str, older_than: float) -> int:
        n = 0
        for k in self.keys(prefix):
            p = self._p(k)
            if p.stat().st_mtime < older_than:
                p.unlink(missing_ok=True)
                n += 1
        return n

    kind = "files"


class PgStorage:
    """Blobs in one small Postgres table. ONE connection is kept open and reused (opening a new one per read took seconds on a far-away
    database and froze the whole server); it reconnects by itself when the database has gone to sleep."""

    kind = "database"

    def __init__(self, url: str) -> None:
        self.url = url
        self._lock = threading.Lock()
        self._conn = None
        self._run(lambda c: c.execute("CREATE TABLE IF NOT EXISTS app_blobs (key text PRIMARY KEY, data bytea NOT NULL, updated double precision NOT NULL)"))

    def _connect(self):
        import psycopg

        return psycopg.connect(self.url, autocommit=True, connect_timeout=15)

    def _run(self, fn):
        with self._lock:
            for attempt in (1, 2):
                try:
                    if self._conn is None or self._conn.closed:
                        self._conn = self._connect()
                    return fn(self._conn)
                except Exception:  # noqa: BLE001 - a dropped connection: reconnect once, then give up
                    try:
                        if self._conn is not None:
                            self._conn.close()
                    except Exception:  # noqa: BLE001
                        pass
                    self._conn = None
                    if attempt == 2:
                        raise

    def get(self, key: str) -> bytes | None:
        row = self._run(lambda c: c.execute("SELECT data FROM app_blobs WHERE key = %s", (key,)).fetchone())
        return bytes(row[0]) if row else None

    def put(self, key: str, data: bytes) -> None:
        self._run(lambda c: c.execute(
            "INSERT INTO app_blobs (key, data, updated) VALUES (%s, %s, %s) ON CONFLICT (key) DO UPDATE SET data = EXCLUDED.data, updated = EXCLUDED.updated",
            (key, data, time.time())))

    def delete(self, key: str) -> bool:
        return self._run(lambda c: c.execute("DELETE FROM app_blobs WHERE key = %s", (key,)).rowcount) > 0

    @staticmethod
    def _like(prefix: str) -> str:
        return prefix.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"

    def keys(self, prefix: str) -> list[str]:
        like = self._like(prefix)
        return self._run(lambda c: [r[0] for r in c.execute("SELECT key FROM app_blobs WHERE key LIKE %s ORDER BY key", (like,)).fetchall()])

    def items(self, prefix: str, suffix: str = "") -> list[tuple[str, bytes]]:
        """Every key and value under a prefix in ONE query (listing calls used to cost one round trip per call). With a suffix only those keys are
        sent over the network: the other kinds of data under the same prefix are never downloaded (they were most of the traffic)."""
        like = self._like(prefix)
        end = self._like(suffix)[:-1] if suffix else ""  # the suffix escaped, without the trailing % that _like adds
        return self._run(lambda c: [(r[0], bytes(r[1])) for r in c.execute(
            "SELECT key, data FROM app_blobs WHERE key LIKE %s AND key LIKE %s ORDER BY key", (like, "%" + end if suffix else "%")).fetchall()])

    def prune(self, prefix: str, older_than: float) -> int:
        like = self._like(prefix)
        return self._run(lambda c: c.execute("DELETE FROM app_blobs WHERE key LIKE %s AND updated < %s", (like, older_than)).rowcount)


def make_storage(directory: str | Path, database_url: str = ""):
    """The database when DATABASE_URL is set and reachable, otherwise files in `directory`."""
    if database_url.startswith(("postgres://", "postgresql://")):
        try:
            return PgStorage(database_url)
        except Exception as exc:  # noqa: BLE001 - never stop the whole app because the database is asleep or full
            logger.error("Cannot use the database for accounts and calls (%s). Using files instead: they are lost if this server has no disk.", type(exc).__name__)
    return FileStorage(directory)
