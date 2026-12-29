"""Langfuse v5 observability integration for Didactics."""
from __future__ import annotations

import os
from typing import Any

from backend.configs import (
    LANGFUSE_BASE_URL,
    LANGFUSE_ENABLED,
    LANGFUSE_ENVIRONMENT,
    LANGFUSE_PUBLIC_KEY,
    LANGFUSE_RELEASE,
    LANGFUSE_SECRET_KEY,
)

_CLIENT: Any = None
_HANDLER: Any = None
_RUN_CONTEXT: dict[str, Any] = {
    "session_id": None,
    "tags": ["didactics"],
    "metadata": {},
    "active": False,
}


def configure_langfuse(
    run_id: str,
    *,
    problem_number: int | None = None,
    language: str = "python",
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Initialize Langfuse v5 client + LangChain CallbackHandler when credentials exist."""
    global _CLIENT, _HANDLER, _RUN_CONTEXT

    public_key = os.getenv("LANGFUSE_PUBLIC_KEY", LANGFUSE_PUBLIC_KEY).strip()
    secret_key = os.getenv("LANGFUSE_SECRET_KEY", LANGFUSE_SECRET_KEY).strip()
    base_url = (
        os.getenv("LANGFUSE_BASE_URL")
        or os.getenv("LANGFUSE_HOST")
        or LANGFUSE_BASE_URL
    ).strip()
    environment = os.getenv("LANGFUSE_ENVIRONMENT", LANGFUSE_ENVIRONMENT).strip() or "default"
    release = os.getenv("LANGFUSE_RELEASE", LANGFUSE_RELEASE).strip() or None
    enabled = os.getenv("LANGFUSE_ENABLED", str(LANGFUSE_ENABLED)).strip().lower() in {
        "1", "true", "yes", "on",
    }

    base_tags = ["didactics", language.lower()]
    run_meta = {
        "run_id": run_id,
        "problem_number": problem_number,
        "language": language,
        **(metadata or {}),
    }

    _CLIENT = None
    _HANDLER = None
    _RUN_CONTEXT = {
        "session_id": run_id,
        "tags": base_tags,
        "metadata": run_meta,
        "active": False,
        "base_url": base_url,
        "environment": environment,
    }

    if not enabled or not public_key or not secret_key:
        return dict(_RUN_CONTEXT)

    os.environ["LANGFUSE_PUBLIC_KEY"] = public_key
    os.environ["LANGFUSE_SECRET_KEY"] = secret_key
    os.environ["LANGFUSE_BASE_URL"] = base_url
    os.environ["LANGFUSE_HOST"] = base_url
    os.environ["LANGFUSE_TRACING_ENVIRONMENT"] = environment

    try:
        from langfuse import Langfuse
        from langfuse.langchain import CallbackHandler

        kwargs: dict[str, Any] = {
            "public_key": public_key,
            "secret_key": secret_key,
            "base_url": base_url,
            "environment": environment,
        }
        if release:
            kwargs["release"] = release
        _CLIENT = Langfuse(**kwargs)
        _HANDLER = CallbackHandler(public_key=public_key)
        _RUN_CONTEXT["active"] = True
    except Exception as exc:
        _CLIENT = None
        _HANDLER = None
        _RUN_CONTEXT["active"] = False
        _RUN_CONTEXT["init_error"] = str(exc)[:300]

    return dict(_RUN_CONTEXT)


def langfuse_is_active() -> bool:
    return bool(_HANDLER is not None and _RUN_CONTEXT.get("active"))


def langfuse_status() -> dict[str, Any]:
    return dict(_RUN_CONTEXT)


def build_langchain_config(
    agent_name: str,
    *,
    provider: str = "",
    model: str = "",
    key_slot: str = "",
    extra_callbacks: list[Any] | None = None,
    previous_interaction_id: str | None = None,
) -> dict[str, Any]:
    """Build LangChain invoke config with single Langfuse callback + stateful Gemini metadata."""
    callbacks: list[Any] = list(extra_callbacks or [])
    if _HANDLER is not None:
        callbacks.append(_HANDLER)

    tags = list(_RUN_CONTEXT.get("tags") or ["didactics"])
    tags.append(agent_name)
    if provider:
        tags.append(provider)
    if previous_interaction_id:
        tags.append("stateful:chained")
    else:
        tags.append("stateful:root")

    metadata = {
        **(_RUN_CONTEXT.get("metadata") or {}),
        "langfuse_session_id": _RUN_CONTEXT.get("session_id"),
        "langfuse_tags": sorted(set(tags)),
        "agent_name": agent_name,
        "provider": provider,
        "model": model,
        "key_slot": key_slot,
        "previous_interaction_id": previous_interaction_id,
    }
    return {
        "callbacks": callbacks,
        "run_name": f"didactics.{agent_name}",
        "tags": sorted(set(tags)),
        "metadata": metadata,
    }


def flush_langfuse() -> None:
    """Flush buffered Langfuse events before exiting."""
    if _CLIENT is not None:
        flush_fn = getattr(_CLIENT, "flush", None)
        if callable(flush_fn):
            try:
                flush_fn()
            except Exception:
                pass
