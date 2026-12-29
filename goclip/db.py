import contextlib
import json
import re
import secrets
import time
from threading import Lock

from prometheus_client import Histogram
from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import URL

from .core.config import DATA, ROOT, cfg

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


acquire_time = Histogram(
    "goclip_pool_wait_seconds", "Database connection checkout including ping"
)
pool_metrics = {"acquisitions": 0, "acquire_seconds": 0.0, "slow_acquires": 0}
_pool_lock = Lock()


@contextlib.contextmanager
def connect(transaction=False):
    started = time.monotonic()
    with engine.begin() if transaction else engine.connect() as conn:
        delay = time.monotonic() - started
        acquire_time.observe(delay)
        with _pool_lock:
            pool_metrics["acquisitions"] += 1
            pool_metrics["acquire_seconds"] += delay
            pool_metrics["slow_acquires"] += int(delay > 0.05)
        yield conn


def init():
    from alembic import command
    from alembic.config import Config
    from alembic.runtime.migration import MigrationContext
    from alembic.script import ScriptDirectory

    config = Config(str(ROOT / "alembic.ini"))
    with engine.connect() as conn:
        if (
            MigrationContext.configure(conn).get_current_revision()
            == ScriptDirectory.from_config(config).get_current_head()
        ):
            return
    if cfg("AUTO_MIGRATE", "1" if sqlite else "0") != "1":
        raise RuntimeError("Run python -m alembic upgrade head before starting GoClip")
    command.upgrade(config, "head")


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
