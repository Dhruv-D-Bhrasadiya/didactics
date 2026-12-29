"""Persistent SQLite prompt (system + user) and response cache for all 5 Didactics agents.

Caches exact rendered system prompt, user prompt (with SHA-256 placeholders for any
attached images so payloads stay compact), schema fingerprint, and validated JSON
response. Shared across retries, resumes, and repeated runs.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, TypeVar

from pydantic import BaseModel

from backend.configs import LLM_CACHE_DIR, LLM_CACHE_ENABLED, LLM_CACHE_TTL_SECONDS

T = TypeVar("T", bound=BaseModel)

_LOCK = threading.RLock()
_CACHE_VERSION = "v1"


@dataclass
class CacheEntry:
    cache_key: str
    agent_name: str
    provider: str
    model: str
    system_prompt: str
    user_prompt: str
    schema_name: str
    response_json: str
    hit_count: int
    created_at: float


def _hash_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _schema_fingerprint(schema: type[BaseModel]) -> str:
    try:
        raw = json.dumps(schema.model_json_schema(), sort_keys=True, ensure_ascii=False)
    except Exception:
        raw = schema.__name__
    return _hash_text(raw)


def compute_cache_key(
    *,
    agent_name: str,
    system_prompt: str,
    user_prompt: str,
    schema: type[BaseModel],
    temperature: float,
    model_hint: str = "",
    media_digests: list[str] | None = None,
) -> str:
    """Compute a deterministic content-addressed SHA-256 cache key."""
    payload = {
        "cache_version": _CACHE_VERSION,
        "agent_name": agent_name,
        "system_prompt_hash": _hash_text(system_prompt),
        "user_prompt_hash": _hash_text(user_prompt),
        "schema_name": schema.__name__,
        "schema_hash": _schema_fingerprint(schema),
        "temperature": round(float(temperature), 3),
        "model_hint": model_hint,
        "media_digests": media_digests or [],
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return _hash_text(canonical)


def extract_prompt_parts_from_template(
    prompt,
    inputs: dict[str, Any],
) -> tuple[str, str, list[str]]:
    """Render a ChatPromptTemplate into exact (system_prompt, user_prompt, media_digests)."""
    messages = prompt.format_messages(**inputs)
    return extract_prompt_parts_from_messages(messages)


def extract_prompt_parts_from_messages(messages: list[Any]) -> tuple[str, str, list[str]]:
    """Extract (system_prompt, user_prompt, media_digests) from LangChain messages."""
    system_parts: list[str] = []
    user_parts: list[str] = []
    media_digests: list[str] = []

    for msg in messages:
        role = getattr(msg, "type", "") or getattr(msg, "role", "")
        content = getattr(msg, "content", "")
        if isinstance(content, str):
            text = content
        elif isinstance(content, list):
            chunks: list[str] = []
            for item in content:
                if isinstance(item, dict):
                    item_type = item.get("type")
                    if item_type == "text":
                        chunks.append(str(item.get("text", "")))
                    elif item_type == "image_url":
                        url = str((item.get("image_url") or {}).get("url", ""))
                        digest = _hash_text(url)[:16]
                        media_digests.append(digest)
                        chunks.append(f"[image_sha256:{digest}]")
                    else:
                        chunks.append(json.dumps(item, sort_keys=True, default=str))
                else:
                    chunks.append(str(item))
            text = "\n".join(chunks)
        else:
            text = str(content)

        if role in {"system"}:
            system_parts.append(text)
        else:
            user_parts.append(text)

    return "\n\n".join(system_parts), "\n\n".join(user_parts), media_digests


class PromptResponseCache:
    """Thread-safe persistent SQLite store for exact prompt + structured response caching."""

    def __init__(
        self,
        db_path: Path | None = None,
        *,
        enabled: bool | None = None,
        ttl_seconds: int | None = None,
    ):
        self.enabled = LLM_CACHE_ENABLED if enabled is None else bool(enabled)
        self.ttl_seconds = LLM_CACHE_TTL_SECONDS if ttl_seconds is None else int(ttl_seconds)
        base_dir = Path(db_path).parent if db_path else Path(LLM_CACHE_DIR)
        self.db_path = Path(db_path) if db_path else (base_dir / "llm_cache.sqlite")
        if self.enabled:
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
            self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=15.0)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with _LOCK, self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS llm_cache (
                    cache_key TEXT PRIMARY KEY,
                    agent_name TEXT NOT NULL,
                    provider TEXT NOT NULL,
                    model TEXT NOT NULL,
                    system_prompt TEXT NOT NULL,
                    user_prompt TEXT NOT NULL,
                    media_digests TEXT NOT NULL,
                    schema_name TEXT NOT NULL,
                    response_json TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    hit_count INTEGER NOT NULL DEFAULT 0,
                    last_hit_at REAL
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_llm_cache_agent ON llm_cache(agent_name)"
            )
            conn.commit()

    def get(self, cache_key: str, schema: type[T]) -> tuple[T, CacheEntry] | None:
        if not self.enabled or not self.db_path.exists():
            return None
        now = time.time()
        with _LOCK, self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM llm_cache WHERE cache_key = ?",
                (cache_key,),
            ).fetchone()
            if row is None:
                return None
            if self.ttl_seconds > 0 and (now - float(row["created_at"])) > self.ttl_seconds:
                conn.execute("DELETE FROM llm_cache WHERE cache_key = ?", (cache_key,))
                conn.commit()
                return None
            try:
                parsed = schema.model_validate_json(row["response_json"])
            except Exception:
                # Schema drifted or entry corrupted: evict cleanly.
                conn.execute("DELETE FROM llm_cache WHERE cache_key = ?", (cache_key,))
                conn.commit()
                return None
            new_hits = int(row["hit_count"]) + 1
            conn.execute(
                "UPDATE llm_cache SET hit_count = ?, last_hit_at = ? WHERE cache_key = ?",
                (new_hits, now, cache_key),
            )
            conn.commit()
            entry = CacheEntry(
                cache_key=row["cache_key"],
                agent_name=row["agent_name"],
                provider=row["provider"],
                model=row["model"],
                system_prompt=row["system_prompt"],
                user_prompt=row["user_prompt"],
                schema_name=row["schema_name"],
                response_json=row["response_json"],
                hit_count=new_hits,
                created_at=float(row["created_at"]),
            )
            return parsed, entry

    def set(
        self,
        *,
        cache_key: str,
        agent_name: str,
        provider: str,
        model: str,
        system_prompt: str,
        user_prompt: str,
        schema: type[BaseModel],
        response: BaseModel,
        media_digests: list[str] | None = None,
    ) -> None:
        if not self.enabled:
            return
        response_json = response.model_dump_json()
        now = time.time()
        with _LOCK, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO llm_cache (
                    cache_key, agent_name, provider, model,
                    system_prompt, user_prompt, media_digests,
                    schema_name, response_json, created_at, hit_count, last_hit_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, NULL)
                ON CONFLICT(cache_key) DO UPDATE SET
                    provider = excluded.provider,
                    model = excluded.model,
                    system_prompt = excluded.system_prompt,
                    user_prompt = excluded.user_prompt,
                    media_digests = excluded.media_digests,
                    response_json = excluded.response_json,
                    created_at = excluded.created_at
                """,
                (
                    cache_key,
                    agent_name,
                    provider,
                    model,
                    system_prompt,
                    user_prompt,
                    json.dumps(media_digests or []),
                    schema.__name__,
                    response_json,
                    now,
                ),
            )
            conn.commit()

    def stats(self) -> dict[str, Any]:
        if not self.enabled or not self.db_path.exists():
            return {"enabled": self.enabled, "entries": 0, "total_hits": 0, "by_agent": {}}
        with _LOCK, self._connect() as conn:
            rows = conn.execute(
                "SELECT agent_name, COUNT(*) AS cnt, COALESCE(SUM(hit_count), 0) AS hits "
                "FROM llm_cache GROUP BY agent_name"
            ).fetchall()
        by_agent = {
            row["agent_name"]: {"entries": int(row["cnt"]), "hits": int(row["hits"])}
            for row in rows
        }
        return {
            "enabled": self.enabled,
            "db_path": str(self.db_path),
            "entries": sum(v["entries"] for v in by_agent.values()),
            "total_hits": sum(v["hits"] for v in by_agent.values()),
            "by_agent": by_agent,
        }


# Process-wide default cache instance (overridable via configure_cache)
_DEFAULT_CACHE: PromptResponseCache | None = None


def configure_cache(
    *,
    enabled: bool = True,
    db_path: Path | None = None,
    ttl_seconds: int | None = None,
) -> PromptResponseCache:
    global _DEFAULT_CACHE
    _DEFAULT_CACHE = PromptResponseCache(db_path=db_path, enabled=enabled, ttl_seconds=ttl_seconds)
    return _DEFAULT_CACHE


def get_cache() -> PromptResponseCache:
    global _DEFAULT_CACHE
    if _DEFAULT_CACHE is None:
        _DEFAULT_CACHE = PromptResponseCache()
    return _DEFAULT_CACHE


def write_run_prompt_snapshot(
    run_dir: Path,
    *,
    agent_name: str,
    cache_key: str,
    cache_hit: bool,
    provider: str,
    model: str,
    system_prompt: str,
    user_prompt: str,
    response_json: str,
) -> Path:
    """Persist exact system prompt, user prompt, and response snapshot for inspection per run."""
    cache_dir = Path(run_dir) / "prompt_cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    path = cache_dir / f"{agent_name}.json"
    record = {
        "agent_name": agent_name,
        "cache_key": cache_key,
        "cache_hit": cache_hit,
        "provider": provider,
        "model": model,
        "system_prompt": system_prompt,
        "user_prompt": user_prompt,
        "response_json": json.loads(response_json) if response_json else None,
    }
    path.write_text(json.dumps(record, indent=2, ensure_ascii=False), encoding="utf-8")
    return path
