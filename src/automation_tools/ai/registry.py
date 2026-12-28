"""Which providers exist, what they can do, and how to get one.

Everything that varies between providers lives in PROVIDERS as data. Adding a
provider later is one entry here and no new code, unless it needs a whole new
protocol, in which case it also needs a new family adapter.

Supports both cloud providers and local OpenAI-compatible runtimes (Ollama,
LM Studio) plus custom endpoints via ``AI_BASE_URL`` / ``--base-url`` and
global model override via ``AI_MODEL``.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import replace
from typing import Dict, Iterator, List, Optional
from urllib.parse import urlparse

from automation_tools.ai.base import (
    AIProvider,
    Capability,
    CapabilityError,
    MissingDependencyError,
    MissingKeyError,
    ProviderSpec,
    UnknownProviderError,
)
from automation_tools.core.config import get_env_var

TEXT, VISION, AUDIO = Capability.TEXT, Capability.VISION, Capability.AUDIO

DEFAULT_PROVIDER = "gemini"
LOCAL_PLACEHOLDER_KEY = "local-no-key-required"

PROVIDERS: Dict[str, ProviderSpec] = {
    "gemini": ProviderSpec(
        label="Gemini", family="gemini", base_url=None,
        env_key="GOOGLE_API_KEY", key_hint="AIza…",
        capabilities=frozenset({TEXT, VISION, AUDIO}),
        text_model="gemini-2.5-flash",
        vision_model="gemini-2.5-flash",
        audio_model="gemini-2.5-flash",
    ),
    "openai": ProviderSpec(
        label="OpenAI", family="openai_compat", base_url="https://api.openai.com/v1",
        env_key="OPENAI_API_KEY", key_hint="sk-…",
        capabilities=frozenset({TEXT, VISION, AUDIO}),
        text_model="gpt-4o-mini",
        vision_model="gpt-4o-mini",
        audio_model="whisper-1",
    ),
    "groq": ProviderSpec(
        label="Groq", family="openai_compat", base_url="https://api.groq.com/openai/v1",
        env_key="GROQ_API_KEY", key_hint="gsk_…",
        capabilities=frozenset({TEXT, VISION, AUDIO}),
        # The replacements Groq names for llama-3.3-70b-versatile and
        # llama-4-scout, which it shut down on 2026-08-16; Whisper turbo was not
        # affected. Groq retires models faster than the other providers, and
        # console.groq.com/docs/deprecations lists what goes next and what to
        # move to.
        text_model="openai/gpt-oss-120b",
        vision_model="qwen/qwen3.6-27b",
        audio_model="whisper-large-v3-turbo",
    ),
    "anthropic": ProviderSpec(
        label="Anthropic", family="anthropic", base_url=None,
        env_key="ANTHROPIC_API_KEY", key_hint="sk-ant-…",
        capabilities=frozenset({TEXT, VISION}),
        text_model="claude-sonnet-4-5",
        vision_model="claude-sonnet-4-5",
        max_tokens=8192,
    ),
    "grok": ProviderSpec(
        label="Grok (xAI)", family="openai_compat", base_url="https://api.x.ai/v1",
        env_key="XAI_API_KEY", key_hint="xai-…",
        capabilities=frozenset({TEXT, VISION}),
        text_model="grok-4.5",
        vision_model="grok-4.5",
    ),
    "qwen": ProviderSpec(
        label="Qwen", family="openai_compat",
        base_url="https://dashscope-intl.aliyuncs.com/compatible-mode/v1",
        env_key="DASHSCOPE_API_KEY", key_hint="sk-…",
        capabilities=frozenset({TEXT, VISION}),
        text_model="qwen-plus",
        vision_model="qwen-vl-max",
    ),
    "minimax": ProviderSpec(
        label="MiniMax", family="openai_compat", base_url="https://api.minimax.io/v1",
        env_key="MINIMAX_API_KEY", key_hint="eyJ…",
        capabilities=frozenset({TEXT, VISION}),
        text_model="MiniMax-Text-01",
        vision_model="MiniMax-VL-01",
    ),
    "deepseek": ProviderSpec(
        label="DeepSeek", family="openai_compat", base_url="https://api.deepseek.com/v1",
        env_key="DEEPSEEK_API_KEY", key_hint="sk-…",
        capabilities=frozenset({TEXT}),
        text_model="deepseek-v4-flash",
    ),
    "ollama": ProviderSpec(
        label="Ollama (Local)", family="openai_compat",
        base_url="http://localhost:11434/v1",
        env_key="OLLAMA_API_KEY", key_hint="(optional for local Ollama)",
        capabilities=frozenset({TEXT, VISION}),
        text_model="llama3.2",
        vision_model="llama3.2-vision",
        requires_key=False,
    ),
    "lmstudio": ProviderSpec(
        label="LM Studio (Local)", family="openai_compat",
        base_url="http://localhost:1234/v1",
        env_key="LMSTUDIO_API_KEY", key_hint="(optional for local LM Studio)",
        capabilities=frozenset({TEXT, VISION}),
        text_model="local-model",
        vision_model="local-model",
        requires_key=False,
    ),
}


def _is_local_url(url: Optional[str]) -> bool:
    if not url:
        return False
    host = (urlparse(url).hostname or "").lower()
    return host in ("localhost", "127.0.0.1", "::1", "0.0.0.0") or host.endswith(".local")  # noqa: S104


def providers_with(capability: Capability) -> List[str]:
    """Names of every provider that supports `capability`, in registry order."""
    return [n for n, spec in PROVIDERS.items() if capability in spec.capabilities]


def resolve_name(name: Optional[str] = None) -> str:
    """Explicit argument → AI_PROVIDER → gemini. Raises on an unknown name."""
    chosen = (name or get_env_var("AI_PROVIDER") or DEFAULT_PROVIDER).strip().lower()
    if chosen not in PROVIDERS:
        raise UnknownProviderError(
            f"Unknown provider '{chosen}'. "
            f"Available: {', '.join(PROVIDERS)}"
        )
    return chosen


def resolve_base_url(spec: ProviderSpec, base_url: Optional[str] = None) -> Optional[str]:
    """Explicit ``--base-url`` → ``$AI_BASE_URL`` → provider default."""
    override = (base_url or get_env_var("AI_BASE_URL") or "").strip()
    return override or spec.base_url


def resolve_model(model: Optional[str] = None) -> Optional[str]:
    """Explicit ``--model`` → ``$AI_MODEL`` → None (let provider pick its default)."""
    chosen = (model or get_env_var("AI_MODEL") or "").strip()
    return chosen or None


def resolve_key(
    name: str,
    spec: ProviderSpec,
    api_key: Optional[str] = None,
    *,
    effective_base_url: Optional[str] = None,
) -> str:
    """Explicit key → the provider's own env var.

    Local providers (``requires_key=False``) or custom local endpoints
    (``http://localhost:...``) fall back to a placeholder key instead of
    raising ``MissingKeyError``.
    """
    key = api_key or get_env_var(spec.env_key)
    if key:
        return key
    if not spec.requires_key or _is_local_url(effective_base_url):
        return LOCAL_PLACEHOLDER_KEY
    raise MissingKeyError(
        f"No API key for '{name}'. "
        f"Set {spec.env_key} in your environment or pass --key."
    )


@contextmanager
def _sdk(package: str) -> Iterator[None]:
    """Turns a missing SDK into an error the tools already know how to show."""
    try:
        yield
    except ImportError as e:
        raise MissingDependencyError(
            f"The '{package}' package is required for this provider but is not "
            f"installed. Run: pip install {package}"
        ) from e


def _build(name: str, spec: ProviderSpec, api_key: str,
           model: Optional[str]) -> AIProvider:
    """Constructs the adapter for a spec's family."""
    if spec.family == "openai_compat":
        with _sdk("openai"):
            from automation_tools.ai.openai_compat import OpenAICompatProvider
            return OpenAICompatProvider(name, spec, api_key, model)
    if spec.family == "gemini":
        with _sdk("google-genai"):
            from automation_tools.ai.gemini import GeminiProvider
            return GeminiProvider(name, spec, api_key, model)
    if spec.family == "anthropic":
        with _sdk("anthropic"):
            from automation_tools.ai.anthropic_api import AnthropicProvider
            return AnthropicProvider(name, spec, api_key, model)
    raise UnknownProviderError(f"No adapter for provider family '{spec.family}'")


def get_provider(
    capability: Capability,
    name: Optional[str] = None,
    api_key: Optional[str] = None,
    model: Optional[str] = None,
    base_url: Optional[str] = None,
) -> AIProvider:
    """Resolves, validates and builds a provider ready for `capability`.

    Raises AIProviderError (with a message meant for the user) rather than
    returning None, so callers handle one failure shape.
    """
    resolved = resolve_name(name)
    spec = PROVIDERS[resolved]

    if capability not in spec.capabilities:
        able = providers_with(capability)
        raise CapabilityError(
            f"'{resolved}' does not support {capability.value}.\n"
            f"  Providers with {capability.value}: {', '.join(able)}\n"
            f"  Try: --provider {able[0]}"
        )

    effective_url = resolve_base_url(spec, base_url)
    if effective_url != spec.base_url:
        spec = replace(spec, base_url=effective_url)

    effective_model = resolve_model(model)
    key = resolve_key(resolved, spec, api_key, effective_base_url=effective_url)
    return _build(resolved, spec, key, effective_model)
