"""Multimodal provider boundary."""

from .agent import INSTRUCTION_VERSION, INSTRUCTION_VERSIONS, load_instructions
from .anthropic import AnthropicAgent
from .gemini import GeminiAgent
from .offline import OfflineAgent
from .openai import OpenAIAgent
from .providers import DEFAULT_PROVIDER, PROVIDERS, TRANSCRIPTION_PROVIDER, Provider, provider
from .transcription import transcribe
from .transport import AUDIO_EXTENSIONS, MAX_AUDIO_BYTES, TRANSCRIPTION_MODEL

# The one place a provider selects its agent adapter.
AGENTS = {
    OpenAIAgent.provider: OpenAIAgent,
    AnthropicAgent.provider: AnthropicAgent,
    GeminiAgent.provider: GeminiAgent,
    OfflineAgent.provider: OfflineAgent,
}

__all__ = [
    "AGENTS",
    "AUDIO_EXTENSIONS",
    "AnthropicAgent",
    "DEFAULT_PROVIDER",
    "GeminiAgent",
    "INSTRUCTION_VERSION",
    "INSTRUCTION_VERSIONS",
    "MAX_AUDIO_BYTES",
    "OfflineAgent",
    "OpenAIAgent",
    "PROVIDERS",
    "Provider",
    "TRANSCRIPTION_MODEL",
    "TRANSCRIPTION_PROVIDER",
    "load_instructions",
    "provider",
    "transcribe",
]
