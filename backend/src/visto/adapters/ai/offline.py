"""OpenAI-compatible chat-completions adapter for one local offline server.

Coordinates (base URL, key, model) come from the offline config file, never
from the caller. Wire format: the OpenAI Chat Completions request/response
(docs/references.md), which Ollama, vLLM and llama.cpp all serve. By default
the decision schema travels as a json_schema response format; servers that
only serve json_object are configured with "structured_output": false, which
sends the schema as prompt text instead. Either way the client decodes and
validates every decision strictly. No SDK, no retries, no fallback provider:
an unreachable server is an infrastructure failure, like any other provider.
"""

import base64
import json

from visto.adapters.devices import Platform
from visto.application.ports import PortError
from visto.domain.models import ModelUsage

from . import offline_config
from .agent import Screenshot, VisionAgent, token_usage
from .schema import SCHEMA


class OfflineAgent(VisionAgent):
    provider = "offline"

    def __init__(
        self,
        api_key: str,
        model: str | None = None,
        *,
        platform: Platform = Platform.ANDROID,
        transport=None,
        max_output_tokens: int | None = None,
    ):
        # The config file is mandatory for this provider: it owns the coordinates.
        config = offline_config.load()
        if model is None:
            model = config.model
        if not (api_key or "").strip():
            api_key = config.api_key
        super().__init__(
            api_key,
            model,
            platform=platform,
            transport=transport,
            max_output_tokens=max_output_tokens,
        )
        self._structured = config.structured_output
        if not self._structured:
            # A json_object-only server gets no response schema; the same schema
            # as prompt text keeps the strict local decode reachable.
            self._instructions_suffix = (
                "\n\nRespond with exactly one JSON object, no prose, matching this "
                "decision schema:\n" + json.dumps(SCHEMA, ensure_ascii=False)
            )

    def build_request(
        self, metadata_text: str, screenshots: list[Screenshot], instructions: str
    ) -> dict:
        content = [{"type": "text", "text": metadata_text}]
        for shot in screenshots:
            content.append({"type": "text", "text": shot.description})
            content.append(
                {
                    "type": "image_url",
                    "image_url": {
                        "url": f"data:{shot.media_type};base64,"
                        + base64.b64encode(shot.data).decode("ascii")
                    },
                }
            )
        return {
            "model": self.model,
            "messages": [
                {"role": "system", "content": instructions},
                {"role": "user", "content": content},
            ],
            "max_tokens": self.max_output_tokens,
            # The decision schema itself, or prompt text when the server cannot
            # serve schemas; the client still validates strictly either way.
            "response_format": (
                {
                    "type": "json_schema",
                    "json_schema": {
                        "name": self.schema_name,
                        "strict": True,
                        "schema": SCHEMA,
                    },
                }
                if self._structured
                else {"type": "json_object"}
            ),
        }

    def read_reply(self, response: dict) -> tuple[str, ModelUsage]:
        choices = response.get("choices")
        if type(choices) is not list or len(choices) != 1:
            raise PortError("provider: incomplete_or_failed_response")
        message = choices[0].get("message") if type(choices[0]) is dict else None
        text = message.get("content") if type(message) is dict else None
        if type(text) is not str or not text.strip():
            raise PortError("provider: missing_or_multiple_decisions")
        return text, token_usage(
            response.get("usage"), "prompt_tokens", "completion_tokens"
        )
