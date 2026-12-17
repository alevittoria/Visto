"""Offline provider wire checks with fakes only; no local server is contacted."""

import asyncio
import hashlib
import json
from datetime import UTC, datetime

import pytest

from visto.adapters.ai import PROVIDERS, OfflineAgent, http_worker
from visto.adapters.ai import offline_config
from visto.adapters.ai.agent import INSTRUCTION_VERSION
from visto.adapters.ai.schema import SCHEMA
from visto.application.context import AgentContext, PresentedImage
from visto.application.ports import PortError
from visto.domain.commands import CommandKind
from visto.domain.models import (
    ArtifactRef,
    Conclude,
    Goal,
    ModelIdentity,
    Observation,
    RunConfiguration,
    RunLimits,
)
from visto.domain.run import Run

COORDINATES = {
    "base_url": "http://127.0.0.1:8099/v1",
    "api_key": "local-test-key",
    "model": "test-offline-model",
}

DECISION = {
    "rationale": "Visible evidence",
    "working_plan": "Inspect",
    "previous_effect": None,
    "next": {
        "kind": "conclude",
        "verdict": "inconclusive",
        "explanation": "Insufficient evidence",
        "observation_ids": ["o"],
        "findings": [],
    },
}


@pytest.fixture
def config_file(tmp_path, monkeypatch):
    path = tmp_path / "llm_offline.json"
    path.write_text(json.dumps(COORDINATES), encoding="utf-8")
    monkeypatch.setenv(offline_config.CONFIG_VARIABLE, str(path))
    return path


def make_context(provider, model, width=100, height=200):
    now = datetime.now(UTC)
    run = Run(
        "r",
        "serial",
        Goal("Open the fictional notes app", ()),
        RunConfiguration(
            RunLimits(30000, 4, 6, 1000, 500),
            tuple(CommandKind),
            ModelIdentity(provider, model, INSTRUCTION_VERSION),
            "appium-v1",
        ),
        now,
        now,
    ).start(now)
    content = b"fake screenshot"
    artifact = ArtifactRef(
        "a", "r", "image/png", len(content), hashlib.sha256(content).hexdigest(), "owned/key"
    )
    o = Observation("o", "r", 1, now, "serial", "session", "lease", artifact, width, height, 0)
    return AgentContext(run, (PresentedImage(o, content),), "o")


def offline_reply(text=None):
    return {
        "choices": [
            {
                "message": {
                    "role": "assistant",
                    "content": json.dumps(DECISION) if text is None else text,
                },
                "finish_reason": "stop",
            }
        ],
        "usage": {"prompt_tokens": 13, "completion_tokens": 5},
    }


def run_decide(reply, *, stored_key="", model=None, context=None):
    """One decide() call through a synchronous fake transport; returns (reply, keys, bodies)."""
    model = model or COORDINATES["model"]
    keys, bodies = [], []

    def wire(key, body, timeout):
        keys.append(key)
        bodies.append(json.loads(body))
        return reply

    context = context or make_context("offline", model)
    agent = OfflineAgent(stored_key, model, transport=wire)
    return asyncio.run(agent.decide(context, 1000)), keys, bodies


def test_config_loads_and_validates(config_file):
    config = offline_config.load()
    assert config.base_url == COORDINATES["base_url"]
    assert config.api_key == COORDINATES["api_key"]
    assert config.model == COORDINATES["model"]
    assert offline_config.catalog_default_model() == COORDINATES["model"]
    assert offline_config.key_ready("offline") is True
    assert offline_config.key_ready("openai") is False
    assert "offline" in PROVIDERS


def test_missing_config_fails_loudly(tmp_path, monkeypatch):
    monkeypatch.setenv(offline_config.CONFIG_VARIABLE, str(tmp_path / "absent.json"))
    with pytest.raises(ValueError):
        offline_config.load()
    with pytest.raises(ValueError):
        OfflineAgent("some-key", "some-model")
    assert offline_config.key_ready("offline") is False
    assert offline_config.catalog_default_model() == offline_config.FALLBACK_MODEL


@pytest.mark.parametrize(
    "bad_url",
    ["ftp://127.0.0.1:1/v1", "http://user:pass@127.0.0.1:1/v1", "not-a-url", 123, ""],
)
def test_invalid_base_url_rejected(tmp_path, monkeypatch, bad_url):
    path = tmp_path / "bad.json"
    path.write_text(json.dumps({**COORDINATES, "base_url": bad_url}), encoding="utf-8")
    monkeypatch.setenv(offline_config.CONFIG_VARIABLE, str(path))
    with pytest.raises(ValueError):
        offline_config.load()


def test_empty_config_key_rejected(tmp_path, monkeypatch):
    path = tmp_path / "bad.json"
    path.write_text(json.dumps({**COORDINATES, "api_key": "  "}), encoding="utf-8")
    monkeypatch.setenv(offline_config.CONFIG_VARIABLE, str(path))
    with pytest.raises(ValueError):
        offline_config.load()


def test_round_trip_uses_config_key_and_openai_wire(config_file):
    reply, keys, bodies = run_decide(offline_reply())
    assert isinstance(reply.decision.next, Conclude)
    assert reply.decision.usage.input_tokens == 13
    assert reply.decision.usage.output_tokens == 5
    # No stored key: the config file key is used for the request.
    assert keys == [COORDINATES["api_key"]]
    sent = bodies[0]
    assert sent["model"] == COORDINATES["model"]
    assert sent["max_tokens"] == 4096
    response_format = sent["response_format"]
    assert response_format["type"] == "json_schema"
    assert response_format["json_schema"]["strict"] is True
    assert response_format["json_schema"]["schema"] == SCHEMA
    system, user = sent["messages"]
    assert system["role"] == "system" and system["content"].strip()
    assert user["role"] == "user"
    parts = user["content"]
    assert parts[0]["type"] == "text"
    images = [part for part in parts if part["type"] == "image_url"]
    assert len(images) == 1
    assert images[0]["image_url"]["url"].startswith("data:image/png;base64,")


def test_stored_key_wins_over_config_key(config_file):
    _, keys, _ = run_decide(offline_reply(), stored_key="stored-test-key")
    assert keys == ["stored-test-key"]


def test_json_object_mode_sends_schema_as_prompt_text(config_file):
    # A local server that only serves json_object still gets the schema, as text;
    # the strict client-side decode is unchanged.
    config_file.write_text(
        json.dumps({**COORDINATES, "structured_output": False}), encoding="utf-8"
    )
    reply, _, bodies = run_decide(offline_reply())
    assert isinstance(reply.decision.next, Conclude)
    request = bodies[0]
    assert request["response_format"] == {"type": "json_object"}
    assert "decision schema" in request["messages"][0]["content"]
    assert '"kind"' in request["messages"][0]["content"]


def test_structured_output_must_be_boolean(config_file):
    config_file.write_text(
        json.dumps({**COORDINATES, "structured_output": "yes"}), encoding="utf-8"
    )
    with pytest.raises(ValueError, match="structured_output"):
        offline_config.load()


@pytest.mark.parametrize(
    "reply",
    [
        {},
        {"choices": []},
        {"choices": [{"message": {"content": ""}}]},
        {"choices": [{"message": {"content": None}}]},
    ],
)
def test_malformed_reply_fails_loudly(config_file, reply):
    with pytest.raises(PortError):
        run_decide(reply)


def test_worker_resolves_offline_endpoint_from_config(config_file):
    endpoints = http_worker.resolve_endpoints("offline")
    assert endpoints.inference == "http://127.0.0.1:8099/v1/chat/completions"
    assert endpoints.models == "http://127.0.0.1:8099/v1/models/"
    assert endpoints.auth_header == "Authorization"
    assert endpoints.auth_prefix == "Bearer "


def test_worker_rejects_unknown_provider():
    with pytest.raises(ValueError):
        http_worker.resolve_endpoints("no-such-provider")
