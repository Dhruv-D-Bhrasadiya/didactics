import json
import pytest
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.prompts import ChatPromptTemplate
from pydantic import BaseModel

from backend.agents import llm_factory
from backend.services.llm_cache import (
    PromptResponseCache,
    compute_cache_key,
    configure_cache,
    extract_prompt_parts_from_messages,
)
from backend.services.observability import build_langchain_config, configure_langfuse, flush_langfuse


class DummyOutput(BaseModel):
    answer: str


def test_prompt_response_cache_stores_system_user_and_response(tmp_path):
    cache = PromptResponseCache(db_path=tmp_path / "cache.sqlite", enabled=True)
    key = compute_cache_key(
        agent_name="solver",
        system_prompt="You are a solver.",
        user_prompt="Solve Two Sum.",
        schema=DummyOutput,
        temperature=0.1,
    )
    cache.set(
        cache_key=key,
        agent_name="solver",
        provider="google",
        model="gemini-2.5-flash",
        system_prompt="You are a solver.",
        user_prompt="Solve Two Sum.",
        schema=DummyOutput,
        response=DummyOutput(answer="[0, 1]"),
    )
    hit = cache.get(key, DummyOutput)
    assert hit is not None
    parsed, entry = hit
    assert parsed.answer == "[0, 1]"
    assert entry.system_prompt == "You are a solver."
    assert entry.user_prompt == "Solve Two Sum."
    assert entry.hit_count == 1
    assert cache.stats()["total_hits"] == 1


def test_multimodal_prompt_hashes_image_bytes_compactly():
    msgs = [
        SystemMessage(content="Review frames."),
        HumanMessage(content=[
            {"type": "text", "text": "Scene 1 frame"},
            {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + "A" * 500}},
        ]),
    ]
    sys_p, usr_p, digests = extract_prompt_parts_from_messages(msgs)
    assert sys_p == "Review frames."
    assert "image_sha256:" in usr_p
    assert "A" * 100 not in usr_p
    assert len(digests) == 1


def test_invoke_structured_uses_cache_and_saves_run_snapshot(monkeypatch, tmp_path):
    from langchain_core.runnables import RunnableLambda

    configure_cache(enabled=True, db_path=tmp_path / "cache.sqlite")
    llm_factory.reset_runtime_guards(max_calls=5, run_dir=tmp_path / "run")
    monkeypatch.setenv("GOOGLE_API_KEY", "test-key")
    monkeypatch.delenv("GROQ_API_KEY", raising=False)

    call_count = {"n": 0}

    def _run(_messages):
        call_count["n"] += 1
        return DummyOutput(answer="cached-ok")

    class FakeModel:
        def with_structured_output(self, schema):
            return RunnableLambda(_run)

    monkeypatch.setattr(llm_factory, "_build_model", lambda *a, **kw: FakeModel())
    prompt = ChatPromptTemplate.from_messages([
        ("system", "Sys prompt {tag}"),
        ("human", "User prompt {tag}"),
    ])
    first = llm_factory.invoke_structured(prompt, DummyOutput, {"tag": "v1"}, agent_name="solver")
    second = llm_factory.invoke_structured(prompt, DummyOutput, {"tag": "v1"}, agent_name="solver")

    assert first.answer == "cached-ok"
    assert second.answer == "cached-ok"
    assert call_count["n"] == 1
    assert llm_factory.get_runtime_guard_stats()["llm_calls_used"] == 1

    snapshot = json.loads((tmp_path / "run" / "prompt_cache" / "solver.json").read_text())
    assert snapshot["cache_hit"] is True
    assert "Sys prompt v1" in snapshot["system_prompt"]
    assert "User prompt v1" in snapshot["user_prompt"]


def test_dead_key_circuit_breaker_and_call_budget(monkeypatch, tmp_path):
    from langchain_core.runnables import RunnableLambda

    configure_cache(enabled=False, db_path=tmp_path / "disabled.sqlite")
    llm_factory.reset_runtime_guards(max_calls=3, run_dir=tmp_path / "run")
    monkeypatch.setenv("GOOGLE_API_KEY", "dead-key")
    monkeypatch.setenv("GOOGLE_API_KEY_2", "good-key")
    monkeypatch.delenv("GROQ_API_KEY", raising=False)

    tried = []

    class FakeModel:
        def __init__(self, key):
            self.key = key

        def with_structured_output(self, schema):
            def _run(_messages):
                tried.append(self.key)
                if self.key == "dead-key":
                    raise RuntimeError("429 RESOURCE_EXHAUSTED quota exceeded")
                return DummyOutput(answer="from-good-key")
            return RunnableLambda(_run)

    monkeypatch.setattr(llm_factory, "_build_model", lambda p, m, key, t: FakeModel(key))
    prompt = ChatPromptTemplate.from_messages([("system", "s"), ("human", "{x}")])

    # Call 1 hits dead-key -> banned -> succeeds on good-key
    r1 = llm_factory.invoke_structured(prompt, DummyOutput, {"x": "1"}, agent_name="solver")
    assert r1.answer == "from-good-key"
    assert tried == ["dead-key", "good-key"]

    # Call 2 skips dead-key directly!
    r2 = llm_factory.invoke_structured(prompt, DummyOutput, {"x": "2"}, agent_name="teaching")
    assert r2.answer == "from-good-key"
    assert tried == ["dead-key", "good-key", "good-key"]

    # Call 3 exceeds max_calls=3!
    with pytest.raises(RuntimeError, match="budget exhausted"):
        llm_factory.invoke_structured(prompt, DummyOutput, {"x": "3"}, agent_name="storyboard")


def test_non_retryable_schema_error_fails_fast(monkeypatch, tmp_path):
    from langchain_core.runnables import RunnableLambda

    configure_cache(enabled=False, db_path=tmp_path / "disabled.sqlite")
    llm_factory.reset_runtime_guards(max_calls=10, run_dir=tmp_path / "run")
    monkeypatch.setenv("GOOGLE_API_KEY", "k1")
    monkeypatch.setenv("GOOGLE_API_KEY_2", "k2")
    monkeypatch.delenv("GROQ_API_KEY", raising=False)

    tried = []

    class BoomModel:
        def with_structured_output(self, schema):
            def _run(_messages):
                tried.append(1)
                raise ValueError("Invalid schema: pydantic validation error")
            return RunnableLambda(_run)

    monkeypatch.setattr(llm_factory, "_build_model", lambda *a, **kw: BoomModel())
    prompt = ChatPromptTemplate.from_messages([("system", "s"), ("human", "{x}")])
    with pytest.raises(ValueError, match="validation error"):
        llm_factory.invoke_structured(prompt, DummyOutput, {"x": "1"}, agent_name="solver")
    assert len(tried) == 1


def test_langfuse_config_metadata_and_noop(monkeypatch):
    monkeypatch.delenv("LANGFUSE_PUBLIC_KEY", raising=False)
    monkeypatch.delenv("LANGFUSE_SECRET_KEY", raising=False)
    status = configure_langfuse("run_123", problem_number=142, language="python")
    assert status["active"] is False
    cfg = build_langchain_config("solver", provider="google", model="gemini-2.5-flash", cache_status="miss")
    assert cfg["metadata"]["langfuse_session_id"] == "run_123"
    assert "cache:miss" in cfg["metadata"]["langfuse_tags"]
    flush_langfuse()
