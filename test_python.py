import concurrent.futures
import json
import os
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def test_local(tmp_path, monkeypatch):
    for name in list(os.environ):
        if name.startswith("GOCLIP_") and name != "GOCLIP_FFMPEG":
            monkeypatch.delenv(name)
    monkeypatch.setenv("GOCLIP_DATA_DIR", str(tmp_path))
    from fastapi.testclient import TestClient

    from goclip.db import engine
    from goclip.main import app, worker

    data = {"name": "alice", "password": "test-password"}
    with TestClient(app) as c:
        assert c.get("/").status_code == 200
        u = c.post("/api/v1/auth/register", json=data).json()
        headers = {"Authorization": "Bearer " + u["token"]}
        clip = tmp_path / "sample.mp4"
        subprocess.run(
            [
                worker.FFMPEG,
                "-loglevel",
                "error",
                "-f",
                "lavfi",
                "-i",
                "color=blue:s=320x240:d=3",
                "-c:v",
                "libx264",
                str(clip),
            ],
            check=True,
        )
        r = c.post(
            "/api/v1/videos",
            headers=headers,
            files={"video": ("test.mp4", clip.read_bytes(), "video/mp4")},
            data={"title": "测试 Redis"},
        )
        assert r.status_code == 202, r.text
        vid = r.json()["id"]
        for _ in range(120):
            v = c.get("/api/v1/videos/" + vid).json()
            if v["status"] == "PUBLISHED":
                break
            time.sleep(0.1)
        assert v["status"] == "PUBLISHED" and v["duration_sec"] == 3, v
        r = c.get(v["media_url"], headers={"Range": "bytes=0-7"})
        assert r.status_code == 206 and len(r.content) == 8
        assert v["hls_url"], v
        master = c.get(v["hls_url"])
        assert master.text.count("#EXT-X-STREAM-INF") == 2
        for level in ["low", "high"]:
            variant = c.get(v["hls_url"].replace("master", level))
            assert "#EXT-X-ENDLIST" in variant.text
            segment = c.get(v["hls_url"].replace("master.m3u8", level + "000000.ts"))
            assert (
                segment.headers["content-type"] == "video/mp2t"
                and segment.content[0] == 0x47
            )
        assert (
            c.get(v["hls_url"].rsplit("/", 1)[0] + "/transcript.json").status_code
            == 404
        )
        assert c.get("/api/v1/search?q=redis").json()["items"][0]["id"] == vid
        assert c.get("/api/v1/feed").json()["items"][0]["id"] == vid

        def like(_):
            return c.post(
                "/api/v1/interactions",
                headers=headers,
                json={"video_id": vid, "type": "like"},
            ).status_code

        with concurrent.futures.ThreadPoolExecutor(16) as pool:
            assert set(pool.map(like, range(50))) == {201}
        assert c.get("/api/v1/me", headers=headers).json()["stats"]["Likes"] == 1
        assert (
            c.post(
                "/api/v1/comments/" + vid, headers=headers, json={"text": "test"}
            ).json()[0]["author"]
            == "alice"
        )
        bob = c.post("/api/v1/auth/register", json=dict(data, name="bob")).json()
        assert c.post(
            "/api/v1/follow",
            headers=headers,
            json={"creator": bob["user"]["id"], "on": True},
        ).json()["following"]
        assert c.post(
            "/api/v1/assistant", headers=headers, json={"text": "推荐"}
        ).json()["items"]
        assert (
            c.get("/api/v1/library/like", headers=headers).json()["items"][0]["id"]
            == vid
        )
        assert c.get("/api/v1/library/history").status_code == 401
        for v_id in [
            vid,
            c.post(
                "/api/v1/videos",
                headers=headers,
                json={"title": "Redis 2", "object_key": "dummy"},
            ).json()["id"],
        ]:
            for _ in range(50):
                if c.get("/api/v1/videos/" + v_id).json()["status"] == "PUBLISHED":
                    break
                time.sleep(0.1)
            transcript = worker.BASE / "videos" / v_id / "transcript.json"
            transcript.parent.mkdir(exist_ok=True, parents=True)
            transcript.write_text(
                json.dumps([{"text": "Redis cache", "start": 1, "end": 2}])
            )

        def ask(question):
            r = c.post(
                "/api/v1/assistant/stream", headers=headers, json={"text": question}
            )
            assert r.status_code == 200
            return [json.loads(line[6:]) for line in r.text.splitlines() if line]

        events = ask("Redis")
        assert len(events[0]["sources"]) == 2 and "Redis cache" in events[1]["delta"]

        class Provider(BaseHTTPRequestHandler):
            def do_POST(self):
                self.send_response(200)
                self.end_headers()
                for part in ["first", "second"]:
                    self.wfile.write(
                        (
                            "data: "
                            + json.dumps({"choices": [{"delta": {"content": part}}]})
                            + "\n\n"
                        ).encode()
                    )
                self.wfile.write(
                    b'data: {"usage":{"total_tokens":13}}\n\ndata: [DONE]\n\n'
                )

        with ThreadingHTTPServer(("127.0.0.1", 0), Provider) as server:
            threading.Thread(target=server.serve_forever, daemon=True).start()
            try:
                monkeypatch.setenv(
                    "GOCLIP_QA_URL", f"http://127.0.0.1:{server.server_port}"
                )
                monkeypatch.setenv("GOCLIP_AI_RPM", "1")
                assert [e["delta"] for e in ask("Redis")[1:]] == ["first", "second"]
                assert ask("Redis")[1]["delta"] == "firstsecond"
                assert "Redis cache" in ask("cache")[1]["delta"]
                assert "goclip_model_tokens_total 13" in c.get("/metrics").text
            finally:
                server.shutdown()
    engine.dispose()
    with TestClient(app) as c:
        assert (
            c.post("/api/v1/auth/login", json=data).json()["user"]["id"]
            == u["user"]["id"]
        )
        assert c.get("/api/v1/videos/" + vid).json()["like_count"] == 1
    engine.dispose()
