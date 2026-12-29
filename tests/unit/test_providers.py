from pathlib import Path


def test_window_retry_uses_new_stream_and_skips_completed(tmp_path, monkeypatch):
    from goclip import timeline, ai
    from goclip.db import init

    init()
    monkeypatch.setenv("GOCLIP_ASR_URL", "mock")
    monkeypatch.setenv("GOCLIP_ASR_MODEL", "SenseVoiceSmall")
    calls = []

    def fake(kind, **kw):
        data = kw["files"]["file"][1].read()
        calls.append(data)
        return {} if len(calls) == 2 else {"text": "ok"}

    def ff(*args):
        Path(args[-1]).write_bytes(args[1].encode())

    monkeypatch.setattr(ai, "model", fake)
    monkeypatch.setattr("time.sleep", lambda _: None)
    for _ in range(2):
        parts = timeline.speech(tmp_path / "v.mp4", 24, ff, "window-job")
        assert [p["start"] for p in parts] == [0, 15]
    assert calls == [b"0", b"15", b"15"]


def test_provider_metering(monkeypatch):
    from goclip import providers, ai

    class Fake:
        def request(self, kind, **kwargs):
            return {
                "usage": {"total_tokens": 100},
                "choices": [{"message": {"content": "ok"}}],
            }

    monkeypatch.setenv("GOCLIP_QA_URL", "mock")
    monkeypatch.setenv("GOCLIP_QA_USD_PER_MILLION", "2")
    monkeypatch.setitem(providers.providers, "QA", Fake())
    before = ai.counts.copy()
    assert ai.chat("a", {}, "fallback") == "ok"
    assert ai.counts["tokens"] - before["tokens"] == 100
    assert ai.counts["cost_microusd"] - before["cost_microusd"] == 200
