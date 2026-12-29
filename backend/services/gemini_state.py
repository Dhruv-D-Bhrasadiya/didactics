"""Server-side stateful Gemini Interactions API state tracker.

Persists per-key-slot interaction IDs inside the run's existing `run_state.json`
(no separate SQLite cache DB). Enables Gemini's server-side stateful context &
implicit prefix caching via `previous_interaction_id` with `store=True`.

Branching topology per Google API key slot:
- `solver` -> root (previous_interaction_id = None, or own id on retry)
- `teaching` -> chains from `solver` (or own id on retry)
- `storyboard` -> chains from `teaching` (or own id on retry)
- `animator_scene_XX` -> chains from own prior id on repair, else `storyboard`
- `review` / `review_rendered_frames` -> chains from own prior id, else `storyboard`

Because server-side interactions are scoped to the Google Cloud project/account
that created them, interaction IDs are NEVER shared across different API key slots.
"""
from __future__ import annotations

import threading
from typing import Any

_LOCK = threading.RLock()
_ENABLED: bool = True
_STORE: Any = None  # Optional CheckpointStore instance for persistence in run_state.json
_INTERACTIONS: dict[str, dict[str, str]] = {}  # {key_slot: {agent_name: interaction_id}}
_TOTAL_CACHED_TOKENS: int = 0
_CHAINED_TURNS: int = 0


def configure_gemini_state(*, enabled: bool = True, checkpoint_store: Any = None) -> None:
    """Bind stateful Gemini tracking to a pipeline run (restoring IDs on --resume_run)."""
    global _ENABLED, _STORE, _INTERACTIONS, _TOTAL_CACHED_TOKENS, _CHAINED_TURNS
    with _LOCK:
        _ENABLED = bool(enabled)
        _STORE = checkpoint_store
        _TOTAL_CACHED_TOKENS = 0
        _CHAINED_TURNS = 0
        _INTERACTIONS = {}
        if checkpoint_store is not None:
            try:
                saved = checkpoint_store.state().get("gemini_interactions") or {}
                if isinstance(saved, dict):
                    _INTERACTIONS = {
                        str(slot): {str(k): str(v) for k, v in mapping.items() if v}
                        for slot, mapping in saved.items()
                        if isinstance(mapping, dict)
                    }
            except Exception:
                _INTERACTIONS = {}


def is_stateful_enabled() -> bool:
    with _LOCK:
        return _ENABLED


def _parent_chain(agent_name: str) -> list[str]:
    """Return ordered lookup candidates for `previous_interaction_id`."""
    name = (agent_name or "").strip().lower()
    if name == "solver":
        return ["solver"]
    if name == "teaching":
        return ["teaching", "solver"]
    if name == "storyboard":
        return ["storyboard", "teaching", "solver"]
    if name.startswith("animator_scene_"):
        return [name, "storyboard", "teaching", "solver"]
    if name.startswith("review"):
        return [name, "storyboard", "teaching", "solver"]
    return [name, "storyboard", "teaching", "solver"]


def get_previous_interaction_id(key_slot: str, agent_name: str) -> str | None:
    """Return the best warm server-side interaction ID for (key_slot, agent_name)."""
    with _LOCK:
        if not _ENABLED:
            return None
        slot_map = _INTERACTIONS.get(key_slot) or {}
        for candidate in _parent_chain(agent_name):
            iid = slot_map.get(candidate)
            if iid:
                return iid
        return None


def record_interaction(
    key_slot: str,
    agent_name: str,
    interaction_id: str | None,
    *,
    cached_tokens: int = 0,
    used_previous_id: str | None = None,
) -> None:
    """Persist a newly created server-side interaction ID and cache-token stats."""
    global _TOTAL_CACHED_TOKENS, _CHAINED_TURNS
    with _LOCK:
        if cached_tokens and cached_tokens > 0:
            _TOTAL_CACHED_TOKENS += int(cached_tokens)
        if used_previous_id:
            _CHAINED_TURNS += 1
        if not _ENABLED or not interaction_id:
            return
        slot_map = _INTERACTIONS.setdefault(key_slot, {})
        slot_map[agent_name] = str(interaction_id).strip()
        snapshot = {slot: dict(m) for slot, m in _INTERACTIONS.items()}
        store = _STORE
    if store is not None:
        try:
            store.update_state(gemini_interactions=snapshot)
        except Exception:
            pass


def clear_interaction_id(key_slot: str, interaction_id: str) -> None:
    """Forget an expired/deleted server-side interaction ID so the next attempt re-roots cleanly."""
    with _LOCK:
        slot_map = _INTERACTIONS.get(key_slot)
        if not slot_map:
            return
        removed = [k for k, v in slot_map.items() if v == interaction_id]
        for k in removed:
            slot_map.pop(k, None)
        snapshot = {slot: dict(m) for slot, m in _INTERACTIONS.items()}
        store = _STORE
    if removed and store is not None:
        try:
            store.update_state(gemini_interactions=snapshot)
        except Exception:
            pass


def get_gemini_state_stats() -> dict[str, Any]:
    with _LOCK:
        return {
            "enabled": _ENABLED,
            "chained_turns": _CHAINED_TURNS,
            "total_cached_tokens": _TOTAL_CACHED_TOKENS,
            "stored_interactions_by_key": {
                slot: dict(mapping) for slot, mapping in _INTERACTIONS.items()
            },
        }
