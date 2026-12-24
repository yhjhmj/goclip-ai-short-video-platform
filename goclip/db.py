import contextlib
import json
import os
import re
import secrets
import time
from pathlib import Path
from threading import Lock

from dotenv import dotenv_values
from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.engine import URL

ROOT = Path(__file__).resolve().parent.parent
if os.getenv("GOCLIP_LOAD_ENV", "1") == "1":
    # Keep local credentials paired with their endpoint; never send them to a URL override.
    local = dotenv_values(ROOT / ".env", encoding="utf-8-sig", interpolate=False)
    if not os.getenv("GOCLIP_QA_URL"):
        for name in ("GOCLIP_QA_URL", "GOCLIP_QA_MODEL", "GOCLIP_QA_KEY"):
            if local.get(name):
                os.environ.setdefault(name, local[name])
    if local.get("SILICONFLOW_API_KEY"):
        os.environ.setdefault("SILICONFLOW_API_KEY", local["SILICONFLOW_API_KEY"])
    del local


def cfg(name, default=""):
    return os.getenv("GOCLIP_" + name) or default


def configure_siliconflow():
    key = os.getenv("SILICONFLOW_API_KEY")
    if not key:
        return
    for kind, path, model in (
        ("ASR", "audio/transcriptions", "FunAudioLLM/SenseVoiceSmall"),
        ("EMBED", "embeddings", "BAAI/bge-m3"),
        ("RERANK", "rerank", "BAAI/bge-reranker-v2-m3"),
        ("VISION", "chat/completions", "Qwen/Qwen3-VL-8B-Instruct"),
    ):
        if cfg(kind + "_URL") or cfg(kind + "_ENABLED", "1") == "0":
            continue
        prefix = "GOCLIP_" + kind + "_"
        os.environ[prefix + "URL"] = "https://api.siliconflow.cn/v1/" + path
        os.environ[prefix + "MODEL"] = cfg(kind + "_MODEL", model)
        os.environ[prefix + "KEY"] = key
    if not cfg("QDRANT_URL") and cfg("EMBED_URL"):
        os.environ["GOCLIP_QDRANT_URL"] = "local"


configure_siliconflow()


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
        for ddl in [
            "job_traces(video_id VARCHAR(64) PRIMARY KEY, parent VARCHAR(128))",
            "ai_steps(job VARCHAR(96), stage VARCHAR(80), version VARCHAR(64), payload LONGTEXT, expires BIGINT, PRIMARY KEY(job,stage,version))",
            "vector_outbox(video_id VARCHAR(64), model VARCHAR(64), state VARCHAR(16), due BIGINT, owner VARCHAR(64), attempts INT DEFAULT 0, offset_idx INT DEFAULT 0, expected INT DEFAULT 0, error VARCHAR(120), PRIMARY KEY(video_id,model))",
            "knowledge_sets(id VARCHAR(64) PRIMARY KEY, actor VARCHAR(64), title VARCHAR(120))",
            "knowledge_items(set_id VARCHAR(64),video_id VARCHAR(64), PRIMARY KEY(set_id,video_id))",
            "ai_sessions(id VARCHAR(64) PRIMARY KEY,actor VARCHAR(64),scope VARCHAR(80),title VARCHAR(160),updated BIGINT)",
            "ai_turns(id VARCHAR(64) PRIMARY KEY,session_id VARCHAR(64),question TEXT,answer LONGTEXT,refs LONGTEXT,created BIGINT)",
        ]:
            c.exec_driver_sql("CREATE TABLE IF NOT EXISTS " + ddl)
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
            ("vector_outbox", "by_due", "model,state,due"),
            ("ai_steps", "by_expiry", "expires"),
            ("ai_sessions", "by_user", "actor,updated"),
            ("ai_turns", "by_session", "session_id,created"),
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
