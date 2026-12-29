import os
import threading
from pathlib import Path
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.prompts import ChatPromptTemplate
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_groq import ChatGroq

from backend.configs import GEMINI_MODEL, GROQ_MODEL, MAX_LLM_CALLS_PER_RUN
from backend.services.llm_cache import (
    compute_cache_key,
    extract_prompt_parts_from_messages,
    extract_prompt_parts_from_template,
    get_cache,
    write_run_prompt_snapshot,
)
from backend.services.llm_telemetry import AgentTelemetryCallback, log_agent_event
from backend.services.observability import build_langchain_config, record_cache_hit_event

_GUARD_LOCK = threading.Lock()
_EXHAUSTED_KEYS: set[tuple[str, str]] = set()
_CALLS_USED: int = 0
_MAX_CALLS: int = MAX_LLM_CALLS_PER_RUN
_RUN_DIR: Path | None = None


def reset_runtime_guards(*, max_calls: int | None = None, run_dir: Path | None = None) -> None:
    """Reset per-run call budget and dead-key circuit breaker state."""
    global _EXHAUSTED_KEYS, _CALLS_USED, _MAX_CALLS, _RUN_DIR
    with _GUARD_LOCK:
        _EXHAUSTED_KEYS = set()
        _CALLS_USED = 0
        _MAX_CALLS = MAX_LLM_CALLS_PER_RUN if max_calls is None else max(1, int(max_calls))
        _RUN_DIR = Path(run_dir).resolve() if run_dir else None


def get_runtime_guard_stats() -> dict:
    with _GUARD_LOCK:
        return {
            "llm_calls_used": _CALLS_USED,
            "max_llm_calls": _MAX_CALLS,
            "exhausted_keys": sorted(f"{p}/{k}" for p, k in _EXHAUSTED_KEYS),
        }


def _consume_call_budget(agent_name: str) -> None:
    global _CALLS_USED
    with _GUARD_LOCK:
        if _CALLS_USED >= _MAX_CALLS:
            raise RuntimeError(
                f"Stopped before calling '{agent_name}': per-run LLM call budget exhausted "
                f"({_CALLS_USED}/{_MAX_CALLS}). Adjust MAX_LLM_CALLS_PER_RUN or --max_llm_calls if intended."
            )
        _CALLS_USED += 1


def _mark_key_exhausted(provider: str, key_slot: str) -> None:
    with _GUARD_LOCK:
        _EXHAUSTED_KEYS.add((provider, key_slot))


def _is_key_exhausted(provider: str, key_slot: str) -> bool:
    with _GUARD_LOCK:
        return (provider, key_slot) in _EXHAUSTED_KEYS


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
        return ChatGoogleGenerativeAI(
            model=model,
            google_api_key=key,
            temperature=temperature,
            max_retries=0,
            streaming=True,
        )
    return ChatGroq(
        model=model,
        api_key=key,
        temperature=temperature,
        max_retries=0,
        streaming=True,
    )


def get_llm(temperature: float = 0.2) -> BaseChatModel:
    candidates = _providers()
    if not candidates:
        raise RuntimeError("Configure GOOGLE_API_KEY and/or GROQ_API_KEY in .env.")
    provider, model, _, key = candidates[0]
    return _build_model(provider, model, key, temperature)


def _is_quota_or_auth_error(error: Exception) -> bool:
    message = str(error).lower()
    markers = (
        "429", "resource_exhausted", "resource exhausted", "quota",
        "insufficient_quota", "billing", "credit", "rate limit",
        "401", "403", "api key not valid", "invalid api key", "unauthorized",
    )
    status = getattr(error, "status_code", None) or getattr(error, "code", None)
    return status in (401, 403, 429) or any(marker in message for marker in markers)


def _is_provider_api_error(error: Exception) -> bool:
    message = str(error).lower()
    # Non-retryable payload/schema/context bugs must fail fast instead of burning every key!
    hard_markers = (
        "validation error", "pydantic", "invalid_argument", "context_length",
        "maximum context length", "too many tokens", "request entity too large",
        "schema", "malformed",
    )
    if any(marker in message for marker in hard_markers):
        return False
    if _is_quota_or_auth_error(error):
        return True
    transient_markers = (
        "503", "502", "504", "500", "unavailable", "busy", "overloaded",
        "timeout", "temporarily", "connection reset", "internal server error",
        "capacity", "model not found", "model unavailable",
    )
    status = getattr(error, "status_code", None) or getattr(error, "code", None)
    return (
        any(marker in message for marker in transient_markers)
        or (isinstance(status, int) and status >= 500)
        or "ratelimit" in type(error).__name__.lower()
    )


def _save_snapshot(
    *,
    agent_name: str,
    cache_key: str,
    cache_hit: bool,
    provider: str,
    model_name: str,
    system_prompt: str,
    user_prompt: str,
    response_json: str,
) -> None:
    if _RUN_DIR is None:
        return
    try:
        write_run_prompt_snapshot(
            _RUN_DIR,
            agent_name=agent_name,
            cache_key=cache_key,
            cache_hit=cache_hit,
            provider=provider,
            model=model_name,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            response_json=response_json,
        )
    except Exception:
        pass


def invoke_structured(
    prompt: ChatPromptTemplate,
    schema,
    inputs: dict,
    *,
    agent_name: str,
    temperature: float = 0.1,
):
    system_prompt, user_prompt, media_digests = extract_prompt_parts_from_template(prompt, inputs)
    cache = get_cache()
    cache_key = compute_cache_key(
        agent_name=agent_name,
        system_prompt=system_prompt,
        user_prompt=user_prompt,
        schema=schema,
        temperature=temperature,
        model_hint=f"{GEMINI_MODEL}|{GROQ_MODEL}",
        media_digests=media_digests,
    )
    cached = cache.get(cache_key, schema)
    if cached is not None:
        result, entry = cached
        log_agent_event(agent_name, "cache_hit", {
            "cache_key": cache_key,
            "original_provider": entry.provider,
            "original_model": entry.model,
            "hit_count": entry.hit_count,
            "tokens_saved": True,
        })
        record_cache_hit_event(agent_name, cache_key, schema.__name__)
        _save_snapshot(
            agent_name=agent_name,
            cache_key=cache_key,
            cache_hit=True,
            provider=entry.provider,
            model_name=entry.model,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            response_json=entry.response_json,
        )
        return result

    candidates = [item for item in _providers() if not _is_key_exhausted(item[0], item[2])]
    if not candidates:
        all_candidates = _providers()
        if not all_candidates:
            raise RuntimeError("No LLM API keys configured. Add GOOGLE_API_KEY and/or GROQ_API_KEY to .env.")
        raise RuntimeError(
            f"All configured LLM keys are exhausted/disabled for this run: "
            f"{get_runtime_guard_stats()['exhausted_keys']}"
        )

    failures = []
    for provider, model_name, key_slot, key in candidates:
        _consume_call_budget(agent_name)
        callback = AgentTelemetryCallback(agent_name, provider, model_name, key_slot)
        config = build_langchain_config(
            agent_name,
            provider=provider,
            model=model_name,
            key_slot=key_slot,
            extra_callbacks=[callback],
            cache_status="miss",
        )
        try:
            model = _build_model(provider, model_name, key, temperature).with_structured_output(schema)
            result = (prompt | model).invoke(inputs, config=config)
            log_agent_event(agent_name, "provider_selected", {
                "provider": provider, "model": model_name, "key_slot": key_slot, "cache_key": cache_key,
            })
            cache.set(
                cache_key=cache_key,
                agent_name=agent_name,
                provider=provider,
                model=model_name,
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                schema=schema,
                response=result,
                media_digests=media_digests,
            )
            _save_snapshot(
                agent_name=agent_name,
                cache_key=cache_key,
                cache_hit=False,
                provider=provider,
                model_name=model_name,
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                response_json=result.model_dump_json(),
            )
            return result
        except Exception as exc:
            if _is_quota_or_auth_error(exc):
                _mark_key_exhausted(provider, key_slot)
            failures.append(f"{provider}/{key_slot}: {type(exc).__name__}: {exc}")
            log_agent_event(agent_name, "provider_failure", {
                "provider": provider, "model": model_name,
                "key_slot": key_slot, "error": str(exc)[:500],
            })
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
    """Multimodal structured invocation for sampled rendered frames; Gemini only, cached."""
    system_prompt, user_prompt, media_digests = extract_prompt_parts_from_messages(messages)
    cache = get_cache()
    cache_key = compute_cache_key(
        agent_name=agent_name,
        system_prompt=system_prompt,
        user_prompt=user_prompt,
        schema=schema,
        temperature=temperature,
        model_hint=GEMINI_MODEL,
        media_digests=media_digests,
    )
    cached = cache.get(cache_key, schema)
    if cached is not None:
        result, entry = cached
        log_agent_event(agent_name, "cache_hit", {
            "cache_key": cache_key,
            "original_provider": entry.provider,
            "original_model": entry.model,
            "hit_count": entry.hit_count,
            "tokens_saved": True,
        })
        record_cache_hit_event(agent_name, cache_key, schema.__name__)
        _save_snapshot(
            agent_name=agent_name,
            cache_key=cache_key,
            cache_hit=True,
            provider=entry.provider,
            model_name=entry.model,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            response_json=entry.response_json,
        )
        return result

    candidates = [
        item for item in _providers()
        if item[0] == "google" and not _is_key_exhausted(item[0], item[2])
    ]
    if not candidates:
        raise RuntimeError("No active Google key is available for multimodal frame review.")

    failures = []
    for provider, model_name, key_slot, key in candidates:
        _consume_call_budget(agent_name)
        callback = AgentTelemetryCallback(agent_name, provider, model_name, key_slot)
        config = build_langchain_config(
            agent_name,
            provider=provider,
            model=model_name,
            key_slot=key_slot,
            extra_callbacks=[callback],
            cache_status="miss",
        )
        try:
            model = _build_model(provider, model_name, key, temperature).with_structured_output(schema)
            result = model.invoke(messages, config=config)
            log_agent_event(agent_name, "multimodal_provider_selected", {
                "provider": provider, "model": model_name, "key_slot": key_slot, "cache_key": cache_key,
            })
            cache.set(
                cache_key=cache_key,
                agent_name=agent_name,
                provider=provider,
                model=model_name,
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                schema=schema,
                response=result,
                media_digests=media_digests,
            )
            _save_snapshot(
                agent_name=agent_name,
                cache_key=cache_key,
                cache_hit=False,
                provider=provider,
                model_name=model_name,
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                response_json=result.model_dump_json(),
            )
            return result
        except Exception as exc:
            if _is_quota_or_auth_error(exc):
                _mark_key_exhausted(provider, key_slot)
            failures.append(f"{key_slot}: {type(exc).__name__}: {exc}")
            log_agent_event(agent_name, "multimodal_provider_failure", {
                "provider": provider, "model": model_name, "key_slot": key_slot,
                "error": str(exc)[:500],
            })
            if not _is_provider_api_error(exc):
                raise
    raise RuntimeError("All Google keys failed for rendered-frame review. " + " | ".join(failures))
