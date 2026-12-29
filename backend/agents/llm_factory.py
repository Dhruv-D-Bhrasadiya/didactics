import os
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.prompts import ChatPromptTemplate
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_groq import ChatGroq

from backend.configs import GEMINI_MODEL, GROQ_MODEL
from backend.services.llm_telemetry import AgentTelemetryCallback, log_agent_event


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


def _providers() -> list[tuple[str, str, str, str]]:
    result = [("google", GEMINI_MODEL, name, key) for name, key in _key_slots("GOOGLE_API_KEY")]
    result.extend(("groq", GROQ_MODEL, name, key) for name, key in _key_slots("GROQ_API_KEY"))
    return result


def _build_model(provider: str, model: str, key: str, temperature: float) -> BaseChatModel:
    if provider == "google":
        return ChatGoogleGenerativeAI(model=model, google_api_key=key, temperature=temperature,
                                      max_retries=0, streaming=True)
    return ChatGroq(model=model, api_key=key, temperature=temperature, max_retries=0, streaming=True)


def get_llm(temperature: float = 0.2) -> BaseChatModel:
    candidates = _providers()
    if not candidates:
        raise RuntimeError("Configure GOOGLE_API_KEY and/or GROQ_API_KEY in .env.")
    provider, model, _, key = candidates[0]
    return _build_model(provider, model, key, temperature)


def _is_provider_api_error(error: Exception) -> bool:
    message = str(error).lower()
    markers = ("429", "rate limit", "resource_exhausted", "quota", "credit", "billing",
               "insufficient_quota", "503", "unavailable", "busy", "overloaded", "timeout",
               "temporarily", "connection reset", "internal server error", "resource exhausted",
               "capacity", "model not found", "model unavailable")
    status = getattr(error, "status_code", None) or getattr(error, "code", None)
    return (any(marker in message for marker in markers) or
            (isinstance(status, int) and status >= 400) or
            "apierror" in type(error).__name__.lower() or
            "ratelimit" in type(error).__name__.lower())


def invoke_structured(prompt: ChatPromptTemplate, schema, inputs: dict, *, agent_name: str, temperature: float = 0.1):
    candidates = _providers()
    if not candidates:
        raise RuntimeError("No LLM API keys configured. Add GOOGLE_API_KEY and/or GROQ_API_KEY to .env.")
    failures = []
    for provider, model_name, key_slot, key in candidates:
        callback = AgentTelemetryCallback(agent_name, provider, model_name, key_slot)
        try:
            model = _build_model(provider, model_name, key, temperature).with_structured_output(schema)
            result = (prompt | model).invoke(inputs, config={"callbacks": [callback]})
            log_agent_event(agent_name, "provider_selected", {"provider": provider, "model": model_name, "key_slot": key_slot})
            return result
        except Exception as exc:
            failures.append(f"{provider}/{key_slot}: {type(exc).__name__}: {exc}")
            log_agent_event(agent_name, "provider_failure", {"provider": provider, "model": model_name,
                             "key_slot": key_slot, "error": str(exc)[:500]})
            if not _is_provider_api_error(exc):
                raise
    raise RuntimeError("All configured LLM keys/providers failed. " + " | ".join(failures))


def invoke_structured_messages(messages: list, schema, *, agent_name: str, temperature: float = 0.0):
    """Multimodal structured invocation for sampled rendered frames; Gemini only."""
    candidates = [item for item in _providers() if item[0] == "google"]
    if not candidates:
        raise RuntimeError("No Google key is available for multimodal frame review.")
    failures = []
    for provider, model_name, key_slot, key in candidates:
        callback = AgentTelemetryCallback(agent_name, provider, model_name, key_slot)
        try:
            model = _build_model(provider, model_name, key, temperature).with_structured_output(schema)
            result = model.invoke(messages, config={"callbacks": [callback]})
            log_agent_event(agent_name, "multimodal_provider_selected",
                            {"provider": provider, "model": model_name, "key_slot": key_slot})
            return result
        except Exception as exc:
            failures.append(f"{key_slot}: {type(exc).__name__}: {exc}")
            log_agent_event(agent_name, "multimodal_provider_failure",
                            {"provider": provider, "model": model_name, "key_slot": key_slot,
                             "error": str(exc)[:500]})
            if not _is_provider_api_error(exc):
                raise
    raise RuntimeError("All Google keys failed for rendered-frame review. " + " | ".join(failures))
