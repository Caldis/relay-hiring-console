"""Small DB-API adapter for SQL shared by PostgreSQL and SQLite."""
import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import unquote, urlparse


class Result:
    def __init__(self, cursor):
        self.cursor = cursor
        self.rowcount = cursor.rowcount
        self.columns = [col[0] for col in cursor.description or ()]

    def fetchone(self):
        row = self.cursor.fetchone()
        return dict(zip(self.columns, row)) if row is not None else None

    def fetchall(self):
        return [dict(zip(self.columns, row)) for row in self.cursor.fetchall()]


class Connection:
    def __init__(self, raw, dialect):
        self.raw, self.dialect = raw, dialect

    def _sql(self, sql):
        return sql.replace("?", "%s") if self.dialect == "postgres" else sql

    def execute(self, sql, args=()):
        cur = self.raw.cursor()
        cur.execute(self._sql(sql), tuple(args))
        return Result(cur)

    def executemany(self, sql, rows):
        cur = self.raw.cursor()
        cur.executemany(self._sql(sql), rows)
        return Result(cur)


@contextmanager
def db():
    url = os.getenv("DATABASE_URL")
    if url:
        import pg8000.dbapi
        p = urlparse(url)
        if p.scheme not in ("postgres", "postgresql") or not p.hostname:
            raise ValueError("Unsupported database URL")
        raw = pg8000.dbapi.connect(host=p.hostname, port=p.port or 5432,
                                   user=unquote(p.username or ""), password=unquote(p.password or ""),
                                   database=p.path[1:], timeout=60)
        con = Connection(raw, "postgres")
    else:
        path = Path(os.getenv("DB_PATH", "~/.config/relay-demo/local.db")).expanduser()
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        raw = sqlite3.connect(path, timeout=20)
        raw.execute("PRAGMA foreign_keys = ON")
        con = Connection(raw, "sqlite")
    try:
        yield con
        raw.commit()
    except BaseException:
        raw.rollback()
        raise
    finally:
        raw.close()
