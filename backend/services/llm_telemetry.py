import json
import threading
import time
from pathlib import Path
from typing import Any

from langchain_core.callbacks import BaseCallbackHandler

_LOCK = threading.Lock()
_LOG_PATH: Path | None = None


def set_run_directory(run_dir: Path) -> None:
    """Route all LLM telemetry for the current pipeline process into this run."""
    global _LOG_PATH
    _LOG_PATH = Path(run_dir).resolve() / "telemetry.jsonl"


def _log_path() -> Path:
    global _LOG_PATH
    if _LOG_PATH is None:
        _LOG_PATH = Path("output") / "telemetry.jsonl"
    return _LOG_PATH


def _append(record: dict) -> None:
    path = _log_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with _LOCK, path.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(record, ensure_ascii=False) + "\n")


def _find_number(value: Any, names: tuple[str, ...]) -> int | None:
    if isinstance(value, dict):
        for key, item in value.items():
            if key.lower() in names and isinstance(item, (int, float)):
                return int(item)
        for item in value.values():
            found = _find_number(item, names)
            if found is not None:
                return found
    return None


class AgentTelemetryCallback(BaseCallbackHandler):
    """Collect provider-reported token usage and client-observed latency metrics."""
    def __init__(self, agent_name: str, provider: str, model: str, key_slot: str):
        self.agent_name, self.provider, self.model, self.key_slot = agent_name, provider, model, key_slot
        self.started_at = None
        self.first_token_at = None
        self.last_token_at = None
        self.inter_token_ms = []
        self.tool_names = []
        self.llm_calls = 0

    def on_llm_start(self, serialized, prompts, **kwargs):
        self.llm_calls += 1
        self.started_at = time.perf_counter()

    def on_llm_new_token(self, token: str, **kwargs):
        now = time.perf_counter()
        if self.first_token_at is None:
            self.first_token_at = now
        if self.last_token_at is not None:
            self.inter_token_ms.append((now - self.last_token_at) * 1000)
        self.last_token_at = now

    def on_tool_start(self, serialized, input_str, **kwargs):
        self.tool_names.append((serialized or {}).get("name", "unknown_tool"))

    def on_llm_end(self, response, **kwargs):
        ended = time.perf_counter()
        generations = getattr(response, "generations", []) or []
        message = getattr(generations[0][0], "message", None) if generations and generations[0] else None
        usage = getattr(message, "usage_metadata", None) or {}
        metadata = getattr(message, "response_metadata", None) or {}
        llm_output = getattr(response, "llm_output", None) or {}
        token_usage = llm_output.get("token_usage", {}) if isinstance(llm_output, dict) else {}
        input_tokens = usage.get("input_tokens") or token_usage.get("prompt_tokens") or 0
        output_tokens = usage.get("output_tokens") or token_usage.get("completion_tokens") or 0
        total_tokens = usage.get("total_tokens") or token_usage.get("total_tokens") or input_tokens + output_tokens
        input_details = usage.get("input_token_details", {}) if isinstance(usage, dict) else {}
        cached_tokens = (
            input_details.get("cache_read")
            or _find_number(metadata, ("total_cached_tokens", "cached_content_token_count"))
            or 0
        )
        interaction_id = metadata.get("interaction_id") if isinstance(metadata, dict) else None
        details = usage.get("output_token_details", {}) if isinstance(usage, dict) else {}
        reasoning = _find_number(details, ("reasoning", "reasoning_tokens")) or _find_number(metadata, ("reasoning_tokens", "reasoning_token_count")) or 0
        thinking = _find_number(details, ("thinking", "thinking_tokens")) or _find_number(metadata, ("thoughts_token_count", "thinking_tokens")) or 0
        elapsed = max(0.0, ended - (self.started_at or ended))
        ttft = (self.first_token_at - self.started_at) * 1000 if self.first_token_at and self.started_at else None
        itl = sum(self.inter_token_ms) / len(self.inter_token_ms) if self.inter_token_ms else None
        tpot = ((elapsed * 1000 - (ttft or 0)) / (output_tokens - 1)) if output_tokens > 1 else None
        _append({
            "timestamp_unix": time.time(), "agent": self.agent_name, "provider": self.provider,
            "model": self.model, "key_slot": self.key_slot, "llm_calls": self.llm_calls,
            "input_tokens": input_tokens, "cached_tokens": int(cached_tokens),
            "output_tokens": output_tokens, "total_tokens": total_tokens,
            "thinking_tokens": thinking, "reasoning_tokens": reasoning,
            "interaction_id": interaction_id,
            "ttft_ms": round(ttft, 2) if ttft is not None else None,
            "itl_ms_avg": round(itl, 2) if itl is not None else None,
            "tpot_ms": round(tpot, 2) if tpot is not None else None,
            "generation_latency_ms": round(elapsed * 1000, 2), "tools_called": self.tool_names,
        })


def log_agent_event(agent_name: str, event: str, details: dict[str, Any] | None = None) -> None:
    _append({"timestamp_unix": time.time(), "agent": agent_name, "event": event, "details": details or {}})
