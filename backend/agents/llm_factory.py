import os
import threading
from pathlib import Path
from typing import Any
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.prompts import ChatPromptTemplate
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_groq import ChatGroq

from backend.configs import GEMINI_MODEL, GROQ_MODEL, MAX_LLM_CALLS_PER_RUN
from backend.services.gemini_state import (
    clear_interaction_id,
    get_previous_interaction_id,
    is_stateful_enabled,
    record_interaction,
)
from backend.services.llm_telemetry import AgentTelemetryCallback, log_agent_event
from backend.services.observability import build_langchain_config

_GUARD_LOCK = threading.Lock()
_EXHAUSTED_KEYS: set[tuple[str, str]] = set()
_CALLS_USED: int = 0
_MAX_CALLS: int = MAX_LLM_CALLS_PER_RUN


def reset_runtime_guards(*, max_calls: int | None = None, run_dir: Path | None = None) -> None:
    """Reset per-run call budget and dead-key circuit breaker state."""
    del run_dir  # kept for signature compatibility
    global _EXHAUSTED_KEYS, _CALLS_USED, _MAX_CALLS
    with _GUARD_LOCK:
        _EXHAUSTED_KEYS = set()
        _CALLS_USED = 0
        _MAX_CALLS = MAX_LLM_CALLS_PER_RUN if max_calls is None else max(1, int(max_calls))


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


def _build_model(
    provider: str,
    model: str,
    key: str,
    temperature: float,
    *,
    previous_interaction_id: str | None = None,
) -> BaseChatModel:
    if provider == "google":
        stateful = is_stateful_enabled()
        kwargs: dict[str, Any] = {
            "model": model,
            "google_api_key": key,
            "temperature": temperature,
            "max_retries": 0,
            "streaming": False if stateful else True,
            "use_interactions_api": stateful,
        }
        if stateful:
            kwargs["store"] = True
            if previous_interaction_id:
                kwargs["model_kwargs"] = {"previous_interaction_id": previous_interaction_id}
        return ChatGoogleGenerativeAI(**kwargs)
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


def _is_expired_interaction_error(error: Exception) -> bool:
    message = str(error).lower()
    return (
        "previous_interaction_id" in message
        or "interaction not found" in message
        or ("interaction" in message and ("expired" in message or "not found" in message or "404" in message))
    )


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


def _extract_parsed_and_meta(output: Any) -> tuple[Any, str | None, int]:
    """Unwrap `with_structured_output(..., include_raw=True)` dict or plain model output."""
    if isinstance(output, dict) and "parsed" in output and "raw" in output:
        if output.get("parsing_error") is not None:
            raise output["parsing_error"]
        parsed = output["parsed"]
        raw = output["raw"]
        resp_meta = getattr(raw, "response_metadata", None) or {}
        usage_meta = getattr(raw, "usage_metadata", None) or {}
        interaction_id = resp_meta.get("interaction_id") if isinstance(resp_meta, dict) else None
        in_details = usage_meta.get("input_token_details", {}) if isinstance(usage_meta, dict) else {}
        cached_tokens = int(in_details.get("cache_read") or 0)
        return parsed, interaction_id, cached_tokens
    return output, None, 0


def _invoke_with_stateful_gemini(
    *,
    is_template: bool,
    payload: Any,
    inputs: dict | None,
    schema,
    agent_name: str,
    provider: str,
    model_name: str,
    key_slot: str,
    key: str,
    temperature: float,
):
    prev_id = get_previous_interaction_id(key_slot, agent_name) if provider == "google" else None
    for attempt in range(2):
        _consume_call_budget(agent_name)
        callback = AgentTelemetryCallback(agent_name, provider, model_name, key_slot)
        config = build_langchain_config(
            agent_name,
            provider=provider,
            model=model_name,
            key_slot=key_slot,
            extra_callbacks=[callback],
            previous_interaction_id=prev_id,
        )
        try:
            base_model = _build_model(
                provider,
                model_name,
                key,
                temperature,
                previous_interaction_id=prev_id,
            )
            structured = base_model.with_structured_output(schema, include_raw=True)
            raw_result = (
                (payload | structured).invoke(inputs, config=config)
                if is_template
                else structured.invoke(payload, config=config)
            )
            parsed, new_iid, cached_tokens = _extract_parsed_and_meta(raw_result)
            if provider == "google":
                record_interaction(
                    key_slot,
                    agent_name,
                    new_iid,
                    cached_tokens=cached_tokens,
                    used_previous_id=prev_id,
                )
            log_agent_event(agent_name, "provider_selected", {
                "provider": provider,
                "model": model_name,
                "key_slot": key_slot,
                "stateful": provider == "google" and is_stateful_enabled(),
                "previous_interaction_id": prev_id,
                "interaction_id": new_iid,
                "cached_tokens": cached_tokens,
            })
            return parsed
        except Exception as exc:
            # If a stored server-side interaction expired/vanished, clear it and re-root ONCE cleanly.
            if provider == "google" and prev_id and attempt == 0 and _is_expired_interaction_error(exc):
                log_agent_event(agent_name, "gemini_interaction_expired", {
                    "key_slot": key_slot, "expired_id": prev_id, "error": str(exc)[:300],
                })
                clear_interaction_id(key_slot, prev_id)
                prev_id = None
                continue
            raise


def invoke_structured(
    prompt: ChatPromptTemplate,
    schema,
    inputs: dict,
    *,
    agent_name: str,
    temperature: float = 0.1,
):
    candidates = [item for item in _providers() if not _is_key_exhausted(item[0], item[2])]
    if not candidates:
        if not _providers():
            raise RuntimeError("No LLM API keys configured. Add GOOGLE_API_KEY and/or GROQ_API_KEY to .env.")
        raise RuntimeError(
            f"All configured LLM keys are exhausted/disabled for this run: "
            f"{get_runtime_guard_stats()['exhausted_keys']}"
        )

    failures = []
    for provider, model_name, key_slot, key in candidates:
        try:
            return _invoke_with_stateful_gemini(
                is_template=True,
                payload=prompt,
                inputs=inputs,
                schema=schema,
                agent_name=agent_name,
                provider=provider,
                model_name=model_name,
                key_slot=key_slot,
                key=key,
                temperature=temperature,
            )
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
    """Multimodal structured invocation for sampled rendered frames; stateful Gemini only."""
    candidates = [
        item for item in _providers()
        if item[0] == "google" and not _is_key_exhausted(item[0], item[2])
    ]
    if not candidates:
        raise RuntimeError("No active Google key is available for multimodal frame review.")

    failures = []
    for provider, model_name, key_slot, key in candidates:
        try:
            return _invoke_with_stateful_gemini(
                is_template=False,
                payload=messages,
                inputs=None,
                schema=schema,
                agent_name=agent_name,
                provider=provider,
                model_name=model_name,
                key_slot=key_slot,
                key=key,
                temperature=temperature,
            )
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
