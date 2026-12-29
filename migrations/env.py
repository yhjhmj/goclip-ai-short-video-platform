from alembic import context
from goclip.db import engine, sqlite

with engine.connect() as conn:
    if sqlite:
        conn.exec_driver_sql("PRAGMA journal_mode=WAL")
    elif not conn.exec_driver_sql("SELECT GET_LOCK('goclip_schema_v2',120)").scalar():
        raise RuntimeError("schema upgrade busy")
    conn.commit()
    try:
        context.configure(connection=conn, transaction_per_migration=True)
        with context.begin_transaction():
            context.run_migrations()
    finally:
        if not sqlite:
            conn.exec_driver_sql("SELECT RELEASE_LOCK('goclip_schema_v2')")
