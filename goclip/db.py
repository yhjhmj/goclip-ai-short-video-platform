import contextlib
import json
import os
import re
import secrets
import time
from pathlib import Path
from threading import Lock

from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.engine import URL

ROOT = Path(__file__).resolve().parent.parent


def cfg(name, default=""):
    return os.getenv("GOCLIP_" + name) or default


DATA = Path(cfg("DATA_DIR", ROOT / ".goclip")).resolve()
DATA.mkdir(parents=True, exist_ok=True)
url = cfg("DATABASE_URL", f"sqlite:///{DATA.as_posix()}/app.db")
if cfg("MYSQL_DSN") and not cfg("DATABASE_URL"):
    user, password, host, port, db = re.fullmatch(
        r"([^:]+):(.*)@tcp\((.+):(\d+)\)/([^?]+).*", cfg("MYSQL_DSN")
    ).groups()
    url = URL.create(
        "mysql+pymysql",
        user,
        password,
        host,
        int(port),
        db,
        query={"charset": "utf8mb4"},
    )
engine = create_engine(url, pool_pre_ping=True, pool_size=12, max_overflow=8)
sqlite = engine.dialect.name == "sqlite"
if sqlite:

    @event.listens_for(engine, "connect")
    def configure(conn, _):
        conn.execute("PRAGMA busy_timeout=15000")
        conn.execute("PRAGMA foreign_keys=ON")


pool_metrics = {"acquisitions": 0, "acquire_seconds": 0.0, "slow_acquires": 0}
_pool_lock = Lock()


@contextlib.contextmanager
def connect(transaction=False):
    started = time.monotonic()
    with engine.begin() if transaction else engine.connect() as conn:
        delay = time.monotonic() - started
        with _pool_lock:
            pool_metrics["acquisitions"] += 1
            pool_metrics["acquire_seconds"] += delay
            pool_metrics["slow_acquires"] += int(delay > 0.05)
        yield conn


def init():
    schema = (ROOT / "deployments/schema.sql").read_text(encoding="utf-8-sig")
    if sqlite:
        schema = re.sub(r",\s*INDEX \w+\s*\([^)]+\)", "", schema).replace(
            "BIGINT AUTO_INCREMENT PRIMARY KEY", "INTEGER PRIMARY KEY"
        )
        schema += "CREATE INDEX IF NOT EXISTS recent ON videos(status,created_at); CREATE INDEX IF NOT EXISTS history ON interactions(user_id,created_at); CREATE INDEX IF NOT EXISTS thread ON comments(video_id,id);"
    with engine.begin() as c:
        if sqlite:
            c.exec_driver_sql("PRAGMA journal_mode=WAL")
        c.exec_driver_sql(
            "CREATE TABLE IF NOT EXISTS chunk_sessions(id VARCHAR(64) PRIMARY KEY,author VARCHAR(64) NOT NULL,bytes_total BIGINT NOT NULL,expires BIGINT NOT NULL,published VARCHAR(64))"
        )
        for stmt in schema.split(";"):
            if stmt.strip():
                c.exec_driver_sql(stmt)
        c.exec_driver_sql(
            "CREATE TABLE IF NOT EXISTS python_jobs(video_id VARCHAR(64) PRIMARY KEY, owner VARCHAR(64), lease BIGINT DEFAULT 0, attempts INT DEFAULT 0, state VARCHAR(20), available BIGINT DEFAULT 0)"
        )

        upgrade(c)


def upgrade(c):
    # Install on existing databases too; MySQL DDL commits implicitly.
    if (
        not sqlite
        and not c.exec_driver_sql("SELECT GET_LOCK('goclip_schema_v2',120)").scalar()
    ):
        raise RuntimeError("schema upgrade busy")
    try:
        columns = {x["name"] for x in inspect(c).get_columns("videos")}
        if "hls_url" not in columns:
            c.exec_driver_sql("ALTER TABLE videos ADD COLUMN hls_url VARCHAR(512)")
        if "popularity" not in columns:
            c.exec_driver_sql(
                "ALTER TABLE videos ADD COLUMN popularity BIGINT GENERATED ALWAYS AS (like_count*3+favorite_count*4+play_count+comment_count*2) VIRTUAL"
            )
        c.exec_driver_sql(
            "CREATE TABLE IF NOT EXISTS video_terms(term VARCHAR(64) NOT NULL, video_id VARCHAR(64) NOT NULL, created_at DATETIME NOT NULL, PRIMARY KEY(term,video_id))"
        )
        for table, index, keys in [
            ("videos", "by_heat", "status,popularity,id"),
            ("videos", "by_time", "status,created_at,id"),
            ("videos", "by_author", "author_id,status,created_at,id"),
            ("interactions", "by_actor", "user_id,created_at,id"),
            ("interactions", "by_action", "user_id,type,video_id,created_at"),
            ("python_jobs", "runnable", "state,available,lease"),
            ("video_terms", "by_term", "term,created_at,video_id"),
        ]:
            if index not in {i["name"] for i in inspect(c).get_indexes(table)}:
                c.exec_driver_sql(f"CREATE INDEX {index} ON {table} ({keys})")
    finally:
        if not sqlite:
            c.exec_driver_sql("SELECT RELEASE_LOCK('goclip_schema_v2')")


@contextlib.contextmanager
def write():
    with connect(True) as c:
        if sqlite:
            c.exec_driver_sql("BEGIN IMMEDIATE")
        yield c


def rows(sql, **values):
    with connect() as c:
        return [dict(x) for x in c.execute(text(sql), values).mappings()]


def first(sql, **values):
    return next(iter(rows(sql, **values)), None)


def unpack(v):
    if v and isinstance(v["tags"], str):
        v["tags"] = json.loads(v["tags"]) or []
    return v


def video(vid):
    return unpack(first("SELECT * FROM videos WHERE id=:id", id=vid))


def uid(prefix):
    return prefix + "_" + secrets.token_hex(12)


def secret():
    if cfg("JWT_SECRET"):
        return cfg("JWT_SECRET")
    path = DATA / "session.key"
    if not path.exists():
        try:
            with path.open("x") as f:
                f.write(secrets.token_hex(32))
        except FileExistsError:
            pass
    value = path.read_text().strip()
    if not value:
        raise RuntimeError("empty session key")
    return value
