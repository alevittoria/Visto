"""Shared runtime conversation turn: one stateless multimodal request per decision.

Each provider adapter supplies only its wire request and how to read its reply; the
context, screenshots, bounds and decision decoding are the same for every provider.
No SDK retries, hidden fallback or remote state.
"""

import asyncio
import json
import re
from dataclasses import asdict, dataclass, fields, is_dataclass
from importlib.resources import files
from pathlib import Path

from visto.adapters.devices import Platform
from visto.application.context import AgentContext, AgentReply
from visto.application.ports import PortError
from visto.domain.models import Act, ModelUsage, ObserveAfter

from .imaging import (
    OPENAI_LIMITS,
    ImageLimits,
    Scale,
    present,
    presented_history,
    presented_size,
)
from .providers import provider as catalog_entry
from .schema import decode_decision
from .transport import MAX_REQUEST_BYTES, MAX_RESPONSE_BYTES, request_response

INSTRUCTION_VERSIONS = {
    Platform.ANDROID: "android-agent-v6",
    Platform.IOS: "ios-agent-v4",
}
# The shared core each version renders with; earlier versions keep their own text.
INSTRUCTION_CORES = {
    "android-agent-v3": "agent-core.md",
    "ios-agent-v1": "agent-core.md",
    "android-agent-v4": "agent-core-v2.md",
    "ios-agent-v2": "agent-core-v2.md",
    "android-agent-v5": "agent-core-v3.md",
    "ios-agent-v3": "agent-core-v3.md",
    "android-agent-v6": "agent-core-v4.md",
    "ios-agent-v4": "agent-core-v4.md",
}
# The section injected only into turns whose goal or context carries attachments.
ATTACHMENTS_SECTION = "{{ATTACHMENTS_SECTION}}"
ATTACHMENTS_PROMPT = "agent-attachments.md"
PLATFORM_NOTES_MARKER = "\n<!-- platform notes -->\n"
PLATFORM_NAMES = {Platform.ANDROID: "Android", Platform.IOS: "iOS"}
INSTRUCTION_VERSION = INSTRUCTION_VERSIONS[Platform.ANDROID]
# Bounded correction turns for pure output-format errors. A rejected decision never
# dispatched a device mutation, so re-asking is safe; the no-blind-retry rule governs
# mutations on the tested object, not parsing the model's own reply.
MAX_FORMAT_REPAIRS = 2


def history_data(value):
    """Retain record/command variants which dataclasses.asdict alone would erase."""
    if is_dataclass(value):
        return {
            "record_type": type(value).__name__,
            **{f.name: history_data(getattr(value, f.name)) for f in fields(value)},
        }
    if isinstance(value, tuple):
        return [history_data(v) for v in value]
    return value


def _summarize_command(command) -> str:
    """One compact line per command: its kind plus integer arguments only.

    Typed text and other strings stay out of the history log: they are content,
    not navigation state, and the log exists to keep turns small.
    """
    snake = re.sub(r"(?<!^)(?=[A-Z])", "_", type(command).__name__).lower()
    args = " ".join(
        str(getattr(command, f.name))
        for f in fields(command)
        if isinstance(getattr(command, f.name), int)
    )
    return f"{snake} {args}".strip()


def _summarize_choice(choice) -> str:
    if isinstance(choice.next, Act):
        return _summarize_command(choice.next.command)
    name = type(choice.next).__name__
    snake = re.sub(r"(?<!^)(?=[A-Z])", "_", name).lower()
    if isinstance(choice.next, ObserveAfter):
        return f"{snake} {choice.next.delay_ms}ms"
    return snake


_PROMPT_CACHE: dict[str, str] = {}


def _prompt(name: str) -> str:
    if name in _PROMPT_CACHE:
        return _PROMPT_CACHE[name]
    packaged = files("visto").joinpath(f"prompts/{name}")
    if packaged.is_file():
        text = packaged.read_text(encoding="utf-8")
    else:
        # Source-tree execution; wheels contain the resource at the path above.
        text = (Path(__file__).resolve().parents[4] / "prompts" / name).read_text(
            encoding="utf-8"
        )
    _PROMPT_CACHE[name] = text
    return text


def load_instructions(platform: Platform = Platform.ANDROID, *, attachments: bool = False) -> str:
    """The current instructions for one platform; unknown platforms fail loudly."""
    return render_instructions(INSTRUCTION_VERSIONS[platform], platform, attachments=attachments)


def render_instructions(version: str, platform: Platform, *, attachments: bool = False) -> str:
    """Render one version's core with its platform notes.

    The attachments section is injected only when the turn actually carries
    attachments: rare rules must not dilute attention in ordinary runs.
    """
    # A platform file holds the type_text semantics, the marker line, then the notes.
    type_text, marker, notes = _prompt(f"{version}.md").partition(PLATFORM_NOTES_MARKER)
    if not marker:
        raise ValueError(f"{version}.md is missing the platform notes marker")
    core = _prompt(INSTRUCTION_CORES[version])
    if ATTACHMENTS_SECTION in core:
        section = _prompt(ATTACHMENTS_PROMPT) if attachments else ""
        core = core.replace(ATTACHMENTS_SECTION, section)
    return (
        core.replace("{{PLATFORM}}", PLATFORM_NAMES[platform])
        .replace("{{TYPE_TEXT_SEMANTICS}}", type_text)
        .replace("{{PLATFORM_NOTES}}", notes)
    )


@dataclass(frozen=True, slots=True)
class Screenshot:
    """One presented image and the JSON line that describes it to the model."""

    description: str
    media_type: str
    data: bytes


class VisionAgent:
    """Base class; subclasses set `provider` and implement the two wire methods."""

    provider = ""
    # Used when no model is passed; None means the catalog default.
    default_model: str | None = None
    default_max_output_tokens = 4096
    # Appended to every rendered turn's instructions (provider-specific wire needs).
    _instructions_suffix = ""

    def __init__(
        self,
        api_key: str,
        model: str | None = None,
        *,
        platform: Platform = Platform.ANDROID,
        transport=None,
        max_output_tokens: int | None = None,
    ):
        if model is None:
            model = self.default_model or catalog_entry(self.provider).default_model
        if max_output_tokens is None:
            max_output_tokens = self.default_max_output_tokens
        if not api_key.strip() or not model.strip():
            raise ValueError("Provider key and model are required")
        if type(max_output_tokens) is not int or not 512 <= max_output_tokens <= 16384:
            raise ValueError("Invalid output token bound")
        self._key = api_key
        self.model = model
        self._transport = transport
        self.max_output_tokens = max_output_tokens
        self.platform = platform

    @property
    def schema_name(self) -> str:
        return INSTRUCTION_VERSIONS[self.platform].replace("-", "_")

    def image_limits(self) -> ImageLimits:
        """Sizes the model sees unchanged, so its pixels equal the stated ones."""
        return OPENAI_LIMITS

    def build_request(
        self, metadata_text: str, screenshots: list[Screenshot], instructions: str
    ) -> dict:
        raise NotImplementedError

    def read_reply(self, response: dict) -> tuple[str, ModelUsage]:
        """The single decision text and token usage; raise PortError for refusals."""
        raise NotImplementedError

    async def decide(self, context: AgentContext, timeout_ms: int) -> AgentReply:
        identity = context.run.configuration.identity
        if (identity.provider, identity.model, identity.instruction_version) != (
            self.provider,
            self.model,
            INSTRUCTION_VERSIONS[self.platform],
        ):
            raise PortError("provider: identity_mismatch")
        if type(timeout_ms) is not int or timeout_ms < 1:
            raise ValueError("Invalid inference timeout")
        if len(context.images) > 8 or len(context.recent_decisions) > 20:
            raise PortError("provider: context_limit")
        scales = {}
        limits = self.image_limits()
        for image in context.images:
            o = image.observation
            source = (o.width, o.height)
            scales[o.observation_id] = Scale(source, presented_size(*source, limits))
        current = scales[context.current_observation_id]
        # Short per-turn labels replace long identifiers the model must copy exactly.
        labels = {
            image.observation.observation_id: f"O{i + 1}"
            for i, image in enumerate(context.images)
        }
        if context.previous_action is not None:
            labels[context.previous_action.action_id] = "A1"
        run = context.run
        configuration = run.configuration
        # One compact turn context: the plan appears once, history is a projected
        # log of kinds and outcomes, and internal identifiers/usage never travel.
        metadata = {
            # Attachments are listed separately, without private storage references.
            "original_goal": {
                k: v for k, v in asdict(run.goal).items() if k != "attachments"
            },
            "limits": {
                "max_actions": configuration.limits.max_actions,
                "max_inferences": configuration.limits.max_inferences,
                "max_command_timeout_ms": configuration.limits.max_command_timeout_ms,
                "max_observation_delay_ms": configuration.limits.max_observation_delay_ms,
                "capabilities": [str(kind) for kind in configuration.capabilities],
            },
            "current_observation": labels[context.current_observation_id],
            "working_plan": context.working_plan,
            "previous_action": (
                {
                    "action_id": "A1",
                    "command": _summarize_command(
                        presented_history(context.previous_action, scales, current).command
                    ),
                    "image": labels.get(context.previous_action.observation_id),
                }
                if context.previous_action is not None
                else None
            ),
            "previous_receipt": (
                {
                    "action_id": "A1",
                    "status": str(context.previous_receipt.status),
                    "detail": context.previous_receipt.detail,
                }
                if context.previous_receipt is not None
                else None
            ),
            "steps": [
                {
                    "step": index,
                    "did": _summarize_choice(presented_history(decision, scales, current)),
                    "effect": (
                        str(decision.previous_effect.verdict)
                        if decision.previous_effect is not None
                        else None
                    ),
                }
                for index, decision in enumerate(context.recent_decisions, start=1)
            ],
            "user_answers": [
                {"text": answer.text, "answered_by": answer.answered_by}
                for answer in context.answers
            ],
            "attachments": [
                {
                    "attachment_id": page.attachment_id,
                    "name": page.name,
                    "page": page.page,
                    "page_count": page.page_count,
                    "width": page.width,
                    "height": page.height,
                }
                for page in run.goal.attachments
            ],
        }
        metadata_text = json.dumps(metadata, default=str, ensure_ascii=False)
        if len(metadata_text) > 100000:
            raise PortError("provider: context_limit")
        screenshots = []
        for image in context.images:
            o = image.observation
            scale = scales[o.observation_id]
            media_type, data = o.screenshot.media_type, image.content
            if scale.presented != scale.source:
                try:
                    media_type, data = "image/png", present(data, scale.presented)
                except Exception:
                    raise PortError("provider: unreadable_screenshot") from None
            width, height = scale.presented
            description = json.dumps(
                {
                    "label": labels[o.observation_id],
                    "width": width,
                    "height": height,
                    "rotation": o.rotation,
                    "captured_at": o.captured_at.isoformat(),
                }
            )
            screenshots.append(Screenshot(description, media_type, data))
        for attachment in context.attachments:
            page = attachment.page
            source = (page.width, page.height)
            presented = presented_size(*source, limits)
            media_type, data = page.image.media_type, attachment.content
            if presented != source:
                try:
                    media_type, data = "image/png", present(data, presented)
                except Exception:
                    raise PortError("provider: unreadable_attachment") from None
            description = json.dumps(
                {
                    "attachment_id": page.attachment_id,
                    "name": page.name,
                    "page": page.page,
                    "width": presented[0],
                    "height": presented[1],
                }
            )
            screenshots.append(Screenshot(description, media_type, data))
        request = self.build_request(
            metadata_text,
            screenshots,
            render_instructions(
                INSTRUCTION_VERSIONS[self.platform],
                self.platform,
                attachments=bool(context.run.goal.attachments or context.attachments),
            )
            + self._instructions_suffix,
        )
        repairs = 0
        while True:
            payload = json.dumps(request, ensure_ascii=False).encode("utf-8")
            if len(payload) > MAX_REQUEST_BYTES:
                raise PortError("provider: context_limit")
            try:
                async with asyncio.timeout(timeout_ms / 1000):
                    if self._transport is None:
                        response = await request_response(
                            self._key, payload, timeout_ms, provider=self.provider
                        )
                    else:
                        # Explicit synchronous fakes only. Production owns a killable
                        # subprocess, never an uninterruptible default-executor job.
                        response = self._transport(self._key, payload, timeout_ms)
                if type(response) is not dict:
                    raise PortError("provider: incomplete_or_failed_response")
                text, usage = self.read_reply(response)
                if len(text) > MAX_RESPONSE_BYTES:
                    raise PortError("provider: missing_or_multiple_decisions")
                try:
                    decision = decode_decision(
                        json.loads(text), context, usage, current.to_source
                    )
                except ValueError as error:
                    # Pure format error: nothing was executed, so one bounded
                    # correction turn is safe when the wire format allows it.
                    if (
                        repairs >= MAX_FORMAT_REPAIRS
                        or not self._append_correction(request, text, error)
                    ):
                        raise PortError("provider: malformed_response") from None
                    repairs += 1
                    continue
                return AgentReply(decision, requests_made=repairs + 1)
            except PortError:
                raise
            except TimeoutError:
                raise PortError("provider: timeout") from None
            except Exception:
                raise PortError("provider: malformed_response") from None

    def _append_correction(self, request: dict, previous_text: str, error: Exception) -> bool:
        """Append one correction turn to a wire request that supports multi-turn input.

        Returns False when the wire format has no turn structure (then the malformed
        reply stays terminal). The correction never repeats a device mutation.
        """
        detail = f"{type(error).__name__}: {error}"[:300]
        correction = (
            "Your previous reply was not a valid decision and was discarded; no "
            f"action was executed. Problem: {detail}. Respond again with exactly one "
            "JSON object matching the supplied decision schema."
        )
        messages = request.get("messages")
        if isinstance(messages, list):
            messages.append({"role": "assistant", "content": previous_text[:2000]})
            messages.append({"role": "user", "content": correction})
            return True
        entries = request.get("input")
        if (
            isinstance(entries, list)
            and entries
            and isinstance(entries[0], dict)
            and "role" in entries[0]
        ):
            entries.append(
                {
                    "role": "assistant",
                    "content": [{"type": "output_text", "text": previous_text[:2000]}],
                }
            )
            entries.append(
                {
                    "role": "user",
                    "content": [{"type": "input_text", "text": correction}],
                }
            )
            return True
        return False


def single_text(texts: list[str]) -> str:
    if len(texts) != 1:
        raise PortError("provider: missing_or_multiple_decisions")
    return texts[0]


def token_usage(usage: object, input_name: str, output_name: str) -> ModelUsage:
    usage = usage if isinstance(usage, dict) else {}
    return ModelUsage(usage.get(input_name), usage.get(output_name))
