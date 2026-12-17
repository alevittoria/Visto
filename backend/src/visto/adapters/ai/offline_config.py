"""Offline LLM coordinates read from one local JSON file; never from the caller.

The file holds the base URL, key and model of a single OpenAI-compatible local
server (Ollama, vLLM, llama.cpp, ...). Location: the `VISTO_LLM_OFFLINE_CONFIG`
environment variable, else `backend/config/llm_offline.json` in the source tree;
an installed package must set the variable. A missing or invalid file fails
loudly when an agent is built; there is no silent fallback server.
"""

import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

CONFIG_VARIABLE = "VISTO_LLM_OFFLINE_CONFIG"
# Catalog default when no config file exists; keep it in sync with the file.
FALLBACK_MODEL = "Qwen-35B-A3B-NVFP4.basalt"
# Same shape as transport.PROBE_MODEL_PATTERN; duplicated to avoid an import cycle.
MODEL_PATTERN = re.compile(r"[A-Za-z0-9._-]{1,128}")


@dataclass(frozen=True, slots=True)
class OfflineConfig:
    base_url: str
    api_key: str
    model: str
    # False for servers that only serve json_object; the schema then travels as prompt text.
    structured_output: bool = True


def config_path() -> Path:
    override = os.environ.get(CONFIG_VARIABLE, "").strip()
    if override:
        return Path(override)
    # Source-tree layout: .../backend/src/visto/adapters/ai/offline_config.py
    return Path(__file__).resolve().parents[4] / "config" / "llm_offline.json"


def _clean_url(value: object) -> str:
    if type(value) is not str:
        raise ValueError("Offline LLM config base_url must be a string")
    parsed = urlsplit(value.strip())
    if (
        parsed.scheme not in ("http", "https")
        or not parsed.hostname
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError("Offline LLM config base_url must be a credential-free http(s) URL")
    return value.strip().rstrip("/")


def load() -> OfflineConfig:
    """The coordinates; any problem raises ValueError without leaking file content."""
    path = config_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except OSError:
        raise ValueError(
            "Offline LLM config file is missing; create it or set "
            + CONFIG_VARIABLE
        ) from None
    except ValueError:
        raise ValueError("Offline LLM config file is not valid JSON") from None
    if type(data) is not dict:
        raise ValueError("Offline LLM config file must hold a JSON object")
    base_url = _clean_url(data.get("base_url"))
    key = data.get("api_key", "")
    if type(key) is not str or not key.strip() or len(key) > 8192:
        raise ValueError("Offline LLM config api_key must be a non-empty string")
    model = data.get("model", FALLBACK_MODEL)
    if type(model) is not str or MODEL_PATTERN.fullmatch(model) is None:
        raise ValueError("Offline LLM config model is invalid")
    structured = data.get("structured_output", True)
    if type(structured) is not bool:
        raise ValueError("Offline LLM config structured_output must be a boolean")
    return OfflineConfig(base_url, key.strip(), model, structured)


def catalog_default_model() -> str:
    """The provider catalog default; the fallback constant when no file exists."""
    try:
        return load().model
    except ValueError:
        return FALLBACK_MODEL


def key_ready(provider: str) -> bool:
    """True when the offline provider can run without a stored key.

    The offline config file carries the key, so the operator may skip
    'visto settings set-key' for this provider only.
    """
    if provider != "offline":
        return False
    try:
        return bool(load().api_key.strip())
    except ValueError:
        return False
