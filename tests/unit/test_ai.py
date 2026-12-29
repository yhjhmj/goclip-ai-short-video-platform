import json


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
