import os
import sqlite3
import subprocess
import sys


def test_migrate_existing_and_revert(tmp_path):
    env = dict(os.environ, GOCLIP_DATA_DIR=str(tmp_path))

    def migrate(*args):
        subprocess.run([sys.executable, "-m", "alembic", *args], env=env, check=True)

    migrate("upgrade", "0001")
    with sqlite3.connect(tmp_path / "app.db") as db:
        db.execute("INSERT INTO python_jobs(video_id,state) VALUES('old','queued')")
    for direction, rev in [
        ("upgrade", "head"),
        ("downgrade", "0001"),
        ("upgrade", "head"),
    ]:
        migrate(direction, rev)
        with sqlite3.connect(tmp_path / "app.db") as db:
            assert db.execute(
                'SELECT state FROM python_jobs WHERE video_id="old"'
            ).fetchone() == ("queued",)
            assert (
                "stage"
                in [row[1] for row in db.execute("PRAGMA table_info(python_jobs)")]
            ) == (rev == "head")
