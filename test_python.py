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
    monkeypatch.setenv("GOCLIP_LOAD_ENV", "0")
    monkeypatch.delenv("SILICONFLOW_API_KEY", raising=False)
    from fastapi.testclient import TestClient
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import (
        InMemorySpanExporter,
    )

    from goclip import telemetry
    from goclip.db import engine
    from goclip.main import app, worker

    spans = InMemorySpanExporter()
    telemetry.provider.add_span_processor(SimpleSpanProcessor(spans))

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
        upload_trace = int(r.headers["x-trace-id"], 16)
        assert {"http", "transcode", "ocr"}.issubset(
            {
                s.name
                for s in spans.get_finished_spans()
                if s.context.trace_id == upload_trace
            }
        )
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
        sid = events[0]["session_id"]
        other = {"Authorization": "Bearer " + bob["token"]}
        assert c.get(f"/api/v1/conversations/{sid}", headers=other).status_code == 404
        follow = c.post(
            "/api/v1/assistant/stream",
            headers=headers,
            json={"text": "第二个呢", "session_id": sid},
        )
        assert len(follow.headers["x-trace-id"]) == 32
        selected = json.loads(follow.text.splitlines()[0][6:])["sources"]
        assert [s["video_id"] for s in selected] == [
            events[0]["sources"][1]["video_id"]
        ]
        assert (
            len(c.get(f"/api/v1/conversations/{sid}", headers=headers).json()["turns"])
            == 2
        )
        scope = c.post(
            "/api/v1/knowledge", headers=headers, json={"title": "学习"}
        ).json()["id"]
        path = f"/api/v1/knowledge/{scope}/{vid}"
        assert c.put(path, headers=other, json={}).status_code == 404
        assert c.put(path, headers=headers, json={}).status_code == 200

        def scoped(auth):
            return c.post(
                "/api/v1/assistant/stream",
                headers=auth,
                json={"text": "Redis", "scope": scope},
            )

        assert scoped(other).status_code == 404
        assert [
            s["video_id"]
            for s in json.loads(scoped(headers).text.splitlines()[0][6:])["sources"]
        ] == [vid]
        assert c.put(path, headers=headers, json={"remove": True}).status_code == 200
        assert json.loads(scoped(headers).text.splitlines()[0][6:])["sources"] == []
        check_recovery(monkeypatch, vid)
        assert c.get("/api/v1/library/history", headers=headers).json()["items"] == []
        assert (
            c.post(
                "/api/v1/interactions",
                headers=headers,
                json={"type": "view", "video_id": vid},
            ).status_code
            == 201
        )
        response = c.post(
            "/api/v1/assistant/stream",
            headers=headers,
            json={"text": "总结 Redis", "scope": "watched"},
        )
        analysis = [json.loads(s[6:]) for s in response.text.splitlines() if s]
        assert analysis[0]["stage"] == "plan"
        assert {s["video_id"] for s in analysis[-2]["sources"]} == {vid}
        assert not analysis[-2]["verified"]
        single = c.post(
            f"/api/v1/videos/{vid}/ask", headers=headers, json={"question": "Redis"}
        )
        assert single.json()["sources"][0]["segment_id"] == f"{vid}:0"

        class Provider(BaseHTTPRequestHandler):
            def do_POST(self):
                request = json.loads(
                    self.rfile.read(int(self.headers["Content-Length"]))
                )
                payload = json.loads(request["messages"][-1]["content"])
                if "sources" in payload:
                    ref = payload["sources"][0]["segment_id"]
                    result = {
                        "claims": [
                            {"id": ref, "quote": "Redis cache", "text": "Redis 缓存"},
                            {
                                "id": "other:0",
                                "quote": "Redis cache",
                                "text": "错误视频",
                            },
                        ]
                    }
                else:
                    result = {"accepted": [0], "covered": True}
                self.send_response(200)
                self.end_headers()
                self.wfile.write(
                    json.dumps(
                        {
                            "choices": [{"message": {"content": json.dumps(result)}}],
                            "usage": {"total_tokens": 13},
                        }
                    ).encode()
                )

        with ThreadingHTTPServer(("127.0.0.1", 0), Provider) as server:
            threading.Thread(target=server.serve_forever, daemon=True).start()
            try:
                monkeypatch.setenv(
                    "GOCLIP_QA_URL", f"http://127.0.0.1:{server.server_port}"
                )
                monkeypatch.setenv("GOCLIP_AI_RPM", "4")
                checked = ask("Redis")
                assert (
                    checked[-2]["verified"] and checked[-1]["delta"] == "Redis 缓存 [1]"
                )
                assert "错误视频" not in str(checked)
                assert ask("Redis")[0]["verified"]
                single = c.post(
                    f"/api/v1/videos/{vid}/ask",
                    headers=headers,
                    json={"question": "Redis"},
                ).json()
                assert single["verified"] and single["sources"][0]["video_id"] == vid
                assert single["claims"][0]["quote"] == "Redis cache"
                fallback = ask("cache")
                assert (
                    fallback[-2]["verification"] == "excerpts"
                    and "Redis cache" in fallback[-1]["delta"]
                )
                assert "goclip_model_tokens_total 52" in c.get("/metrics").text
            finally:
                server.shutdown()
    engine.dispose()
    with TestClient(app) as c:
        assert (
            len(c.get(f"/api/v1/conversations/{sid}", headers=headers).json()["turns"])
            == 2
        )
        assert (
            c.delete(f"/api/v1/conversations/{sid}", headers=headers).status_code == 200
        )
        assert c.get(f"/api/v1/conversations/{sid}", headers=headers).status_code == 404
        assert (
            c.post("/api/v1/auth/login", json=data).json()["user"]["id"]
            == u["user"]["id"]
        )
        assert c.get("/api/v1/videos/" + vid).json()["like_count"] == 1
    engine.dispose()


def check_recovery(monkeypatch, vid):
    from sqlalchemy import text

    from goclip import ai, checkpoints, outbox
    from goclip.db import first, write

    def task():
        return first("SELECT * FROM vector_outbox WHERE video_id=:v", v=vid)

    assert task()["state"] == "pending"
    assert first("SELECT * FROM ai_steps WHERE job=:v AND stage='transcode'", v=vid)
    assert checkpoints.step(vid, "test:1", 1, lambda: ["saved"]) == ["saved"]
    assert checkpoints.step(vid, "test:1", 1, lambda: 1 / 0) == ["saved"]
    assert checkpoints.step(vid, "test:1", 2, lambda: ["updated"]) == ["updated"]
    points = {}
    batches = []

    def vectors(values):
        batches.append(len(values))
        return [] if len(batches) == 2 else [[0.1, 0.2] for _ in values]

    def mock(method, path, body):
        if path == "/points/count":
            return {"count": len(points)}
        if path.startswith("/points?"):
            points.update({p["id"]: p for p in body["points"]})

    def process():
        with write() as conn:
            conn.execute(
                text("UPDATE vector_outbox SET due=0 WHERE video_id=:v"), {"v": vid}
            )
            conn.execute(
                text("UPDATE vector_outbox SET due=9999999999 WHERE video_id!=:v"),
                {"v": vid},
            )
        assert outbox.process(lambda _: [{"text": str(i)} for i in range(20)])

    with monkeypatch.context() as patch:
        patch.setattr(ai, "vectors", vectors)
        patch.setattr(ai, "qdrant", mock)
        process()
        assert task()["offset_idx"] == 16 and task()["attempts"] == 1
        process()
        assert (
            task()["state"] == "ready" and len(points) == 21 and batches == [16, 5, 5]
        )
        points.popitem()
        process()
        assert task()["state"] == "ready" and len(points) == 21
    from goclip import agent

    with monkeypatch.context() as patch:
        calls = []
        patch.setenv("GOCLIP_QA_URL", "mock")

        def reply(instruction, data, deadline):
            if isinstance(data, str):
                calls.append("plan")
                return {"queries": ["Redis"]}
            if "sources" in data:
                calls.append("draft")
                return {
                    "claims": [
                        {
                            "id": data["sources"][0]["segment_id"],
                            "quote": "Redis cache",
                            "text": "Redis 缓存",
                        }
                    ]
                }
            calls.append("critic")
            return {"accepted": [0], "covered": True}

        patch.setattr(agent, "structured", reply)
        job = agent.run("user", "总结 Redis", allowed=[vid], resume=True)
        for item in job:
            if item.get("stage") == "critic":
                job.close()
                break
        assert list(agent.run("user", "总结 Redis", allowed=[vid], resume=True))[-2][
            "verified"
        ]
        assert calls == ["plan", "draft", "critic"]


def test_agent_rejects_bad_quotes_and_retrieves_missing_evidence(monkeypatch):
    from goclip import agent

    monkeypatch.setenv("GOCLIP_QA_URL", "mock")
    queries = []

    def find(user, q, **kwargs):
        queries.append(q)
        return [
            {
                "video_id": "a",
                "segments": [
                    {"video_id": "a", "segment_id": "a:0", "text": "过期时间 3600 秒"}
                ],
            }
        ]

    monkeypatch.setattr(agent.retrieval, "retrieve", find)
    responses = iter(
        [
            {"queries": ["缓存"]},
            {
                "claims": [
                    {"id": "a:0", "text": "不受支持", "quote": "永不过期"},
                    {"id": "b:1", "text": "错误引用", "quote": "过期时间"},
                    {"id": "a:0", "text": "过期", "quote": "过期时间"},
                ]
            },
            {"accepted": [], "covered": False, "missing": "过期时间"},
            {"claims": [{"id": "a:0", "text": "一小时", "quote": "3600 秒"}]},
            {"accepted": [0], "covered": True},
        ]
    )

    def provider(kind, **params):
        data = params["json"]["messages"][-1]["content"]
        assert "不受支持" not in data and "错误引用" not in data
        return {"choices": [{"message": {"content": json.dumps(next(responses))}}]}

    monkeypatch.setattr(agent.ai, "model", provider)
    events = list(agent.run("user", "总结缓存"))
    assert queries == ["缓存", "过期时间"]
    assert events[-2]["verified"] and events[-1]["delta"] == "一小时 [1]"


def test_rag_merges_synchronized_tracks_and_ranks_hybrid(monkeypatch):
    from goclip import retrieval

    monkeypatch.setattr(
        retrieval,
        "video",
        lambda v: {"status": "PUBLISHED", "risk_level": "LOW", "title": v},
    )
    monkeypatch.setattr(
        retrieval.ai,
        "nearest",
        lambda *a, **k: [{"payload": {"video": "a", "part": 1}, "score": 0.91}],
    )
    monkeypatch.setattr(
        retrieval.worker,
        "transcript",
        lambda v: [
            {"start": 0, "end": 2, "text": "Redis"},
            {"start": 15, "end": 21, "text": "Redis 缓存配置"},
            {"start": 16, "end": 18, "text": "EXPIRE key 3600", "source": "ocr"},
        ],
    )
    results = retrieval.retrieve("user", "Redis", vid="a")
    assert results[0]["segment_ids"] == ["a:1", "a:2"]
    assert results[0]["start"] == 15 and "3600" in results[0]["text"]
    assert results[1]["start"] == 0


def test_multimodal_partial_failure_and_offsets(tmp_path, monkeypatch):
    from goclip import timeline

    monkeypatch.setenv("GOCLIP_ASR_URL", "mock")
    monkeypatch.setattr(
        timeline.ai,
        "model",
        lambda *a, **k: {
            "segments": [
                {"start": 1, "end": 2, "text": "Redis"},
                {"start": 2, "end": 3, "text": "缓存。"},
            ]
        },
    )

    def fail(*args):
        raise RuntimeError("ocr unavailable")

    monkeypatch.setattr(timeline, "screen", fail)

    def ff(*args):
        args[-1].write_bytes(b"audio")

    parts = timeline.build(tmp_path / "play.mp4", 605, ff, "ffmpeg")
    assert [p["start"] for p in parts] == [1, 601]
    assert parts[1]["text"] == "Redis 缓存。"


def test_sensevoice_windows_and_reranker(tmp_path, monkeypatch):
    from goclip import ai, timeline

    monkeypatch.setenv("GOCLIP_ASR_URL", "mock")
    monkeypatch.setenv("GOCLIP_ASR_MODEL", "FunAudioLLM/SenseVoiceSmall")
    monkeypatch.setenv("GOCLIP_RERANK_URL", "mock")

    def provider(kind, **params):
        if kind == "ASR":
            assert set(params["data"]) == {"model"}
            return {"text": "片段"}
        return {"results": [{"index": 1}, {"index": 0}]}

    monkeypatch.setattr(ai, "model", provider)
    parts = timeline.speech(
        tmp_path / "play.mp4", 32, lambda *a: a[-1].write_bytes(b"test")
    )
    assert [(s["start"], s["end"]) for s in parts] == [(0, 15), (15, 30), (30, 32)]
    assert all(s["approximate"] for s in parts)
    ranked = [(0, 1), (1, 0)]
    assert ai.rerank("词", ranked, parts) == ranked[::-1]
    monkeypatch.setattr(
        ai, "model", lambda *a, **k: {"results": [{"index": 1}, {"index": 1}]}
    )
    assert ai.rerank("词", ranked, parts) == ranked


def test_precise_ocr_citation_and_rejected_drafts(monkeypatch):
    from goclip import agent, retrieval

    monkeypatch.setenv("GOCLIP_QA_URL", "mock")
    monkeypatch.setattr(
        retrieval,
        "video",
        lambda v: {
            "status": "PUBLISHED",
            "risk_level": "LOW",
            "title": "demo",
            "duration_sec": 30,
        },
    )
    monkeypatch.setattr(retrieval.ai, "nearest", lambda *a, **k: [])
    monkeypatch.setattr(
        retrieval.worker,
        "transcript",
        lambda v: [
            {"start": 3, "end": 10, "text": "Redis 配置如下"},
            {"start": 7, "end": 9, "text": "EXPIRE key 3600", "source": "ocr"},
            {"start": 27, "end": 31, "text": "Redis 越界片段"},
            {"start": -1, "end": 2, "text": "Redis 负数片段"},
        ],
    )

    def provider(instruction, data, deadline):
        if "sources" in data:
            assert len(data["sources"]) == 2
            return {
                "claims": [
                    {"id": "v:0", "quote": "3600", "text": "错绑语音"},
                    {"id": "v:1", "quote": "3600", "text": "伪造时间", "start": 25},
                    {"id": "v:1", "quote": "3600", "text": "伪造编号 [9]"},
                    {
                        "id": "v:1",
                        "quote": "EXPIRE key 3600",
                        "text": "过期时间为 3600 秒",
                    },
                ]
            }
        assert len(data["claims"]) == 1
        assert data["context"]["v:1"]["start"] == 7
        return {"accepted": [0], "covered": True}

    monkeypatch.setattr(agent, "structured", provider)
    events = list(agent.run("u", "Redis", quick=True, vid="v"))
    assert events[-2]["sources"][0]["source"] == "ocr"
    assert events[-2]["sources"][0]["start"] == 7
    assert events[-1]["delta"] == "过期时间为 3600 秒 [1]"

    def reject(instruction, data, deadline):
        if "sources" in data:
            return {"claims": [{"id": "v:1", "quote": "3600", "text": "永不过期"}]}
        return {"accepted": [], "covered": False, "missing": "EXPIRE"}

    monkeypatch.setattr(agent, "structured", reject)
    events = list(agent.run("u", "Redis 过期吗", quick=True, vid="v"))
    assert "永不过期" not in str(events)
    assert events[-2]["verification"] == "excerpts"
    assert sum(e.get("stage") == "critic" for e in events) == 2
