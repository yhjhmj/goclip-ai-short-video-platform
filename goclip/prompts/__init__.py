import hashlib
import json
from pathlib import Path
from types import MappingProxyType
from goclip.core.config import cfg

version = cfg("PROMPT_VERSION", "v1")
if version not in {"v1"}:
    raise ValueError("Unsupported prompt version")
raw = Path(__file__).with_name(version + ".json").read_bytes()
PROMPTS = MappingProxyType(json.loads(raw))
PROMPT_ID = version + ":" + hashlib.sha256(raw).hexdigest()[:12]
