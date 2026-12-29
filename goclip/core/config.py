import os
from pathlib import Path

from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[2]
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
