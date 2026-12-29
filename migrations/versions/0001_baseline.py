"""Adopt pre-Alembic installations without dropping existing rows."""

import re
from pathlib import Path
from alembic import op
from sqlalchemy import inspect

revision = "0001"
down_revision = None


def upgrade():
    c = op.get_bind()
    sqlite = c.dialect.name == "sqlite"
    schema = (Path(__file__).with_name("0001_schema.sql")).read_text(
        encoding="utf-8-sig"
    )
    if sqlite:
        schema = re.sub(r",\s*INDEX \w+\s*\([^)]+\)", "", schema).replace(
            "BIGINT AUTO_INCREMENT PRIMARY KEY", "INTEGER PRIMARY KEY"
        )
        schema += "CREATE INDEX IF NOT EXISTS recent ON videos(status,created_at); CREATE INDEX IF NOT EXISTS history ON interactions(user_id,created_at); CREATE INDEX IF NOT EXISTS thread ON comments(video_id,id);"
    c.exec_driver_sql(
        "CREATE TABLE IF NOT EXISTS chunk_sessions(id VARCHAR(64) PRIMARY KEY,author VARCHAR(64) NOT NULL,bytes_total BIGINT NOT NULL,expires BIGINT NOT NULL,published VARCHAR(64))"
    )
    for stmt in schema.split(";"):
        if stmt.strip():
            c.exec_driver_sql(stmt)
    c.exec_driver_sql(
        "CREATE TABLE IF NOT EXISTS python_jobs(video_id VARCHAR(64) PRIMARY KEY, owner VARCHAR(64), lease BIGINT DEFAULT 0, attempts INT DEFAULT 0, state VARCHAR(20), available BIGINT DEFAULT 0)"
    )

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


def downgrade():
    raise RuntimeError("Baseline includes existing data; restore a backup instead")
