import os
import threading
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.prompts import ChatPromptTemplate
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_groq import ChatGroq

from backend.configs import (
    ANTHROPIC_MODEL,
    DEFAULT_LLM_PROVIDER,
    GEMINI_MODEL,
    GROQ_MODEL,
    LLM_FALLBACK_ORDER,
    OPENAI_MODEL,
)
from backend.services.llm_telemetry import AgentTelemetryCallback, log_agent_event
from backend.services.observability import get_llm_callbacks

LLM_PROVIDERS: tuple[str, ...] = ("gemini", "groq", "openai", "anthropic")
_VISION_PROVIDERS: set[str] = {"gemini", "openai"}

_ENV_KEY_PREFIXES = {
    "gemini": "GOOGLE_API_KEY",
    "groq": "GROQ_API_KEY",
    "openai": "OPENAI_API_KEY",
    "anthropic": "ANTHROPIC_API_KEY",
}

_CONFIG_LOCK = threading.Lock()
_ACTIVE_CONFIG: dict = {
    "primary_provider": DEFAULT_LLM_PROVIDER,
    "model_override": None,
    "fallback_order": list(LLM_FALLBACK_ORDER),
}


def normalize_provider(provider: str) -> str:
    p = (provider or DEFAULT_LLM_PROVIDER or "gemini").strip().lower()
    aliases = {"google": "gemini", "google-genai": "gemini", "claude": "anthropic"}
    return aliases.get(p, p)


def default_model_for_provider(provider: str) -> str:
    p = normalize_provider(provider)
    return {
        "gemini": GEMINI_MODEL,
        "groq": GROQ_MODEL,
        "openai": OPENAI_MODEL,
        "anthropic": ANTHROPIC_MODEL,
    }.get(p, GEMINI_MODEL)


def configure_llm(
    provider: str | None = None,
    model: str | None = None,
    fallback_order: list[str] | None = None,
) -> dict:
    """Configure runtime LLM primary provider, optional exact model override, and fallbacks."""
    with _CONFIG_LOCK:
        primary = normalize_provider(provider) if provider else normalize_provider(_ACTIVE_CONFIG["primary_provider"])
        if primary not in LLM_PROVIDERS:
            raise ValueError(f"Unsupported LLM provider '{provider}'. Choose from: {', '.join(LLM_PROVIDERS)}.")
        order = (
            [normalize_provider(p) for p in fallback_order if normalize_provider(p) in LLM_PROVIDERS]
            if fallback_order is not None
            else list(_ACTIVE_CONFIG["fallback_order"])
        )
        # Guarantee primary provider is tried first, then deduplicated fallbacks.
        deduped: list[str] = [primary]
        for item in order:
            if item not in deduped:
                deduped.append(item)
        _ACTIVE_CONFIG["primary_provider"] = primary
        _ACTIVE_CONFIG["model_override"] = model.strip() if model and model.strip() else None
        _ACTIVE_CONFIG["fallback_order"] = deduped
        return dict(_ACTIVE_CONFIG)


def get_llm_config() -> dict:
    with _CONFIG_LOCK:
        return dict(_ACTIVE_CONFIG)


def _key_slots(prefix: str) -> list[tuple[str, str]]:
    found = []
    for name, value in os.environ.items():
        if not value or (name != prefix and not name.startswith(prefix + "_")):
            continue
        suffix = name[len(prefix):].lstrip("_")
        order = 1 if suffix == "" else (int(suffix) if suffix.isdigit() else 10**6)
        found.append((order, name, value))
    found.sort(key=lambda item: (item[0], item[1]))
    return [(name, value) for _, name, value in found]


def configured_providers() -> list[str]:
    """Return provider names that currently have at least one non-empty API key in env."""
    return [
        provider for provider, prefix in _ENV_KEY_PREFIXES.items()
        if _key_slots(prefix)
    ]


def _providers(*, vision_only: bool = False) -> list[tuple[str, str, str, str]]:
    cfg = get_llm_config()
    primary = cfg["primary_provider"]
    model_override = cfg["model_override"]
    order = cfg["fallback_order"] or [primary]

    result: list[tuple[str, str, str, str]] = []
    for provider in order:
        if vision_only and provider not in _VISION_PROVIDERS:
            continue
        prefix = _ENV_KEY_PREFIXES.get(provider)
        if not prefix:
            continue
        model_name = (model_override if (provider == primary and model_override) else default_model_for_provider(provider))
        for slot_name, key in _key_slots(prefix):
            result.append((provider, model_name, slot_name, key))
    return result


def _build_model(provider: str, model: str, key: str, temperature: float) -> BaseChatModel:
    p = normalize_provider(provider)
    if p == "gemini":
        return ChatGoogleGenerativeAI(
            model=model, google_api_key=key, temperature=temperature, max_retries=0, streaming=True
        )
    if p == "groq":
        return ChatGroq(
            model=model, api_key=key, temperature=temperature, max_retries=0, streaming=True
        )
    if p == "openai":
        try:
            from langchain_openai import ChatOpenAI
        except ImportError as exc:
            raise RuntimeError("langchain-openai is not installed. Run `pip install langchain-openai`.") from exc
        return ChatOpenAI(
            model=model, api_key=key, temperature=temperature, max_retries=0, streaming=True
        )
    if p == "anthropic":
        try:
            from langchain_anthropic import ChatAnthropic
        except ImportError as exc:
            raise RuntimeError("langchain-anthropic is not installed. Run `pip install langchain-anthropic`.") from exc
        return ChatAnthropic(
            model=model, api_key=key, temperature=temperature, max_retries=0, streaming=True
        )
    raise ValueError(f"Unsupported LLM provider: {provider}")


def get_llm(temperature: float = 0.2) -> BaseChatModel:
    candidates = _providers()
    if not candidates:
        raise RuntimeError(
            "Configure at least one LLM API key in .env (GOOGLE_API_KEY, GROQ_API_KEY, OPENAI_API_KEY, or ANTHROPIC_API_KEY)."
        )
    provider, model, _, key = candidates[0]
    return _build_model(provider, model, key, temperature)


def _is_provider_api_error(error: Exception) -> bool:
    message = str(error).lower()
    markers = (
        "429", "rate limit", "resource_exhausted", "quota", "credit", "billing",
        "insufficient_quota", "503", "unavailable", "busy", "overloaded", "timeout",
        "temporarily", "connection reset", "internal server error", "resource exhausted",
        "capacity", "model not found", "model unavailable", "not installed", "401", "403",
    )
    status = getattr(error, "status_code", None) or getattr(error, "code", None)
    return (
        any(marker in message for marker in markers)
        or (isinstance(status, int) and status >= 400)
        or "apierror" in type(error).__name__.lower()
        or "ratelimit" in type(error).__name__.lower()
    )


def invoke_structured(
    prompt: ChatPromptTemplate,
    schema,
    inputs: dict,
    *,
    agent_name: str,
    temperature: float = 0.1,
):
    candidates = _providers()
    if not candidates:
        raise RuntimeError(
            "No LLM API keys configured. Add GOOGLE_API_KEY (default), GROQ_API_KEY (fallback), "
            "or OPENAI_API_KEY to .env."
        )
    failures = []
    for provider, model_name, key_slot, key in candidates:
        callback = AgentTelemetryCallback(agent_name, provider, model_name, key_slot)
        callbacks = get_llm_callbacks([callback])
        try:
            model = _build_model(provider, model_name, key, temperature).with_structured_output(schema)
            result = (prompt | model).invoke(
                inputs,
                config={"callbacks": callbacks, "run_name": f"didactics.{agent_name}"},
            )
            log_agent_event(
                agent_name,
                "provider_selected",
                {"provider": provider, "model": model_name, "key_slot": key_slot},
            )
            return result
        except Exception as exc:
            failures.append(f"{provider}/{model_name}/{key_slot}: {type(exc).__name__}: {exc}")
            log_agent_event(
                agent_name,
                "provider_failure",
                {"provider": provider, "model": model_name, "key_slot": key_slot, "error": str(exc)[:500]},
            )
            if not _is_provider_api_error(exc):
                raise
    raise RuntimeError("All configured LLM keys/providers failed. " + " | ".join(failures))


def invoke_structured_messages(
    messages: list,
    schema,
    *,
    agent_name: str,
    temperature: float = 0.0,
):
    """Multimodal structured invocation for Vision QA; supports Gemini and OpenAI."""
    candidates = _providers(vision_only=True)
    if not candidates:
        raise RuntimeError("No vision-capable LLM key (GOOGLE_API_KEY or OPENAI_API_KEY) is available for frame review.")
    failures = []
    for provider, model_name, key_slot, key in candidates:
        callback = AgentTelemetryCallback(agent_name, provider, model_name, key_slot)
        callbacks = get_llm_callbacks([callback])
        try:
            model = _build_model(provider, model_name, key, temperature).with_structured_output(schema)
            result = model.invoke(
                messages,
                config={"callbacks": callbacks, "run_name": f"didactics.{agent_name}"},
            )
            log_agent_event(
                agent_name,
                "multimodal_provider_selected",
                {"provider": provider, "model": model_name, "key_slot": key_slot},
            )
            return result
        except Exception as exc:
            failures.append(f"{provider}/{model_name}/{key_slot}: {type(exc).__name__}: {exc}")
            log_agent_event(
                agent_name,
                "multimodal_provider_failure",
                {"provider": provider, "model": model_name, "key_slot": key_slot, "error": str(exc)[:500]},
            )
            if not _is_provider_api_error(exc):
                raise
    raise RuntimeError("All vision-capable LLM keys failed for rendered-frame review. " + " | ".join(failures))
