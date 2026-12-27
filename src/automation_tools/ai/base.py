"""Vocabulary shared by every provider adapter.

No network logic here and no SDK imports, so it stays cheap to import and the
registry can load it just to list capabilities.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Callable, Optional, Protocol


class Capability(Enum):
    """What a provider can be asked to do. One method on AIProvider each."""

    TEXT = "text"
    VISION = "vision"
    AUDIO = "audio"


class AIProviderError(Exception):
    """Base for every provider-selection failure. Message is user-facing."""


class UnknownProviderError(AIProviderError):
    """The requested provider name is not in the registry."""


class CapabilityError(AIProviderError):
    """The provider exists but cannot do the requested job."""


class MissingKeyError(AIProviderError):
    """No API key was given and the provider's env var is unset."""


class MissingDependencyError(AIProviderError):
    """The provider's SDK is not installed.

    Each adapter imports its SDK lazily, so this only surfaces for the family
    actually being used. It subclasses AIProviderError on purpose: a bare
    ImportError would sail straight through every tool's error handling and
    reach the user as a traceback.
    """


@dataclass(frozen=True, slots=True)
class ProviderSpec:
    """Everything that varies between providers, as data.

    Adding a provider is a new entry in `registry.PROVIDERS` and no new code.
    """

    label: str                          # "Groq", shown in the TUI
    family: str                         # "openai_compat" | "gemini" | "anthropic"
    env_key: str                        # "GROQ_API_KEY"
    key_hint: str                       # "gsk_…", the TUI placeholder
    capabilities: frozenset             # frozenset[Capability]
    text_model: str
    base_url: Optional[str] = None      # None for gemini: its SDK knows its host
    vision_model: Optional[str] = None
    audio_model: Optional[str] = None
    # Anthropic's Messages API requires max_tokens on every call. Other
    # families can also honour it when set.
    max_tokens: int = 4096
    # Local OpenAI-compatible servers (Ollama, LM Studio, llama.cpp) do not
    # require a real API key.
    requires_key: bool = True

    def model_for(self, capability: Capability) -> Optional[str]:
        """The default model for one capability, or None if unsupported."""
        return {
            Capability.TEXT: self.text_model,
            Capability.VISION: self.vision_model,
            Capability.AUDIO: self.audio_model,
        }[capability]


class AIProvider(Protocol):
    """The contract the five AI tools program against.

    Every method returns None on failure, having already reported the problem
    on the console. A tool only has to check for None: it never sees a
    provider-specific exception, whichever provider is behind the call.

    Adapters only implement the methods their provider supports; the registry
    guarantees nobody reaches an unsupported one.
    """

    name: str
    capabilities: frozenset

    def generate_text(self, prompt: str, *, system: Optional[str] = None,
                      model: Optional[str] = None,
                      on_chunk: Optional[Callable[[str], None]] = None) -> Optional[str]:
        """Returns the model's answer to a text prompt (optionally streaming chunks)."""
        ...

    def generate_vision(self, prompt: str, image_bytes: bytes, mime_type: str,
                        *, model: Optional[str] = None) -> Optional[str]:
        """Returns the model's answer to a prompt about an image."""
        ...

    def transcribe(self, filepath: str, *, mode: str = "srt",
                   model: Optional[str] = None) -> Optional[str]:
        """Transcribes an audio or video file as SRT subtitles or plain text."""
        ...
