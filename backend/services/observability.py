"""Unified observability layer for Didactics: LangSmith, Langfuse, and local JSONL telemetry."""
from __future__ import annotations

import os
from typing import Any

from backend.configs import (
    LANGFUSE_ENABLED,
    LANGFUSE_HOST,
    LANGFUSE_PUBLIC_KEY,
    LANGFUSE_SECRET_KEY,
    LANGSMITH_API_KEY,
    LANGSMITH_ENDPOINT,
    LANGSMITH_PROJECT,
    LANGSMITH_TRACING,
)

_LANGFUSE_CLIENT: Any = None
_LANGFUSE_HANDLER: Any = None
_OBSERVABILITY_STATUS: dict[str, Any] = {
    "langsmith_active": False,
    "langfuse_active": False,
    "langsmith_project": LANGSMITH_PROJECT,
    "langfuse_host": LANGFUSE_HOST,
}


def _create_langfuse_handler(session_id: str | None = None, metadata: dict[str, Any] | None = None):
    """Support both Langfuse v3 (`langfuse.langchain`) and v2 (`langfuse.callback`) SDKs."""
    global _LANGFUSE_CLIENT
    public_key = os.getenv("LANGFUSE_PUBLIC_KEY", LANGFUSE_PUBLIC_KEY)
    secret_key = os.getenv("LANGFUSE_SECRET_KEY", LANGFUSE_SECRET_KEY)
    host = os.getenv("LANGFUSE_HOST", os.getenv("LANGFUSE_BASE_URL", LANGFUSE_HOST))
    enabled = os.getenv("LANGFUSE_ENABLED", str(LANGFUSE_ENABLED)).strip().lower() in {
        "1", "true", "yes", "on"
    }
    if not enabled or not public_key or not secret_key:
        return None

    # Ensure SDK picks up configured env values
    os.environ.setdefault("LANGFUSE_PUBLIC_KEY", public_key)
    os.environ.setdefault("LANGFUSE_SECRET_KEY", secret_key)
    os.environ.setdefault("LANGFUSE_HOST", host)
    os.environ.setdefault("LANGFUSE_BASE_URL", host)

    # Try Langfuse v3 API first
    try:
        from langfuse import Langfuse
        from langfuse.langchain import CallbackHandler as LangfuseV3Handler
        _LANGFUSE_CLIENT = Langfuse(public_key=public_key, secret_key=secret_key, host=host)
        return LangfuseV3Handler(public_key=public_key)
    except Exception:
        pass

    # Fallback to Langfuse v2 API
    try:
        from langfuse.callback import CallbackHandler as LangfuseV2Handler
        handler = LangfuseV2Handler(
            public_key=public_key,
            secret_key=secret_key,
            host=host,
            session_id=session_id,
            metadata=metadata or {},
        )
        _LANGFUSE_CLIENT = getattr(handler, "langfuse", None)
        return handler
    except Exception:
        return None


def configure_observability(
    run_id: str,
    problem_number: int | None = None,
    language: str = "python",
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Configure LangSmith and Langfuse tracing for the current pipeline run."""
    global _LANGFUSE_HANDLER, _OBSERVABILITY_STATUS

    ls_key = os.getenv("LANGSMITH_API_KEY", os.getenv("LANGCHAIN_API_KEY", LANGSMITH_API_KEY))
    ls_enabled = os.getenv("LANGSMITH_TRACING", os.getenv("LANGCHAIN_TRACING_V2", str(LANGSMITH_TRACING))).strip().lower() in {
        "1", "true", "yes", "on"
    }
    ls_project = os.getenv("LANGSMITH_PROJECT", os.getenv("LANGCHAIN_PROJECT", LANGSMITH_PROJECT))
    ls_endpoint = os.getenv("LANGSMITH_ENDPOINT", os.getenv("LANGCHAIN_ENDPOINT", LANGSMITH_ENDPOINT))

    langsmith_active = bool(ls_enabled and ls_key)
    if langsmith_active:
        os.environ["LANGSMITH_TRACING"] = "true"
        os.environ["LANGCHAIN_TRACING_V2"] = "true"
        os.environ["LANGSMITH_API_KEY"] = ls_key
        os.environ["LANGCHAIN_API_KEY"] = ls_key
        os.environ["LANGSMITH_PROJECT"] = ls_project
        os.environ["LANGCHAIN_PROJECT"] = ls_project
        os.environ["LANGSMITH_ENDPOINT"] = ls_endpoint
        os.environ["LANGCHAIN_ENDPOINT"] = ls_endpoint

    trace_meta = {
        "run_id": run_id,
        "problem_number": problem_number,
        "language": language,
        **(metadata or {}),
    }
    _LANGFUSE_HANDLER = _create_langfuse_handler(session_id=run_id, metadata=trace_meta)
    langfuse_active = _LANGFUSE_HANDLER is not None

    _OBSERVABILITY_STATUS = {
        "langsmith_active": langsmith_active,
        "langsmith_project": ls_project,
        "langfuse_active": langfuse_active,
        "langfuse_host": os.getenv("LANGFUSE_HOST", LANGFUSE_HOST),
    }
    return dict(_OBSERVABILITY_STATUS)


def get_llm_callbacks(extra_callbacks: list[Any] | None = None) -> list[Any]:
    """Return active callbacks (local telemetry + optional Langfuse handler)."""
    callbacks: list[Any] = list(extra_callbacks or [])
    if _LANGFUSE_HANDLER is not None:
        callbacks.append(_LANGFUSE_HANDLER)
    return callbacks


def observability_status() -> dict[str, Any]:
    return dict(_OBSERVABILITY_STATUS)


def flush_observability() -> None:
    """Flush buffered Langfuse traces before process exit."""
    for target in (_LANGFUSE_HANDLER, _LANGFUSE_CLIENT):
        if target is None:
            continue
        flush_fn = getattr(target, "flush", None)
        if callable(flush_fn):
            try:
                flush_fn()
            except Exception:
                pass
