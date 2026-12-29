from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient
from sqlalchemy import text


def test_owned_failure_concurrent_retry_and_recovery(monkeypatch):
    from goclip.db import first, write
    from goclip.main import app, worker

    monkeypatch.setattr(worker, "work", lambda stop: stop.wait())

    def fail(*args):
        raise TimeoutError("private service details")

    process = worker.process
    with TestClient(app) as client:
        assert client.get("/readyz").status_code == 200

        def account(name):
            u = client.post(
                "/api/v1/auth/register", json={"name": name, "password": "local-test"}
            ).json()
            return {"Authorization": "Bearer " + u["token"]}

        owner, other = account("publisher"), account("another")
        vid = client.post(
            "/api/v1/videos",
            json={"title": "demo", "object_key": "demo"},
            headers=owner,
        ).json()["id"]
        url = "/api/v1/jobs/" + vid
        assert client.get(url).status_code == 401
        assert client.get(url, headers=other).status_code == 404
        with write() as c:
            c.execute(
                text("UPDATE python_jobs SET attempts=3 WHERE video_id=:v"), dict(v=vid)
            )
        monkeypatch.setattr(worker, "process", fail)
        worker.run_one(vid)
        result = client.get("/api/v1/jobs?state=failed", headers=owner).json()["items"][
            0
        ]
        assert result["video_id"] == vid and result["error_code"] == "TimeoutError"
        assert "private service" not in str(result)
        assert client.post(url + "/retry", headers=other).status_code == 404
        with ThreadPoolExecutor(2) as pool:
            assert sorted(
                pool.map(
                    lambda _: client.post(url + "/retry", headers=owner).status_code,
                    range(2),
                )
            ) == [202, 409]
        monkeypatch.setattr(worker, "process", process)
        worker.run_one(vid)
        worker.run_one(vid, True)
        job = client.get(url, headers=owner).json()
        assert (
            job["video_status"] == "PUBLISHED"
            and job["attempts"] == 1
            and job["state"] == "done"
        )
        with write() as c:
            c.execute(
                text(
                    "UPDATE vector_outbox SET state='failed',offset_idx=16 WHERE video_id=:v"
                ),
                dict(v=vid),
            )
        assert client.post(url + "/retry?kind=index", headers=owner).status_code == 202
        assert (
            first("SELECT offset_idx FROM vector_outbox WHERE video_id=:v", v=vid)[
                "offset_idx"
            ]
            == 16
        )
        assert client.get(url, headers=owner).json()["state"] == "done"


def test_single_keyword_matches_original_ranking():
    from goclip.db import init, rows, write
    from goclip.feed import lookup

    init()
    with write() as c:
        c.execute(
            text(
                "INSERT INTO video_terms(term,video_id,created_at) VALUES('raretest',:v,:date)"
            ),
            [dict(v=f"clip{i}", date=f"2026-01-0{1 + i % 3}") for i in range(90)],
        )
    expected = rows(
        "SELECT video_id,COUNT(*) hits FROM video_terms WHERE term='raretest' GROUP BY video_id ORDER BY hits DESC,MAX(created_at) DESC,video_id LIMIT 60"
    )
    assert lookup({"raretest"}) == [v["video_id"] for v in expected]
