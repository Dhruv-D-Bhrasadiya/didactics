import pytest
from langchain_core.messages import AIMessage
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.runnables import RunnableLambda
from pydantic import BaseModel

from backend.agents import llm_factory
from backend.services.checkpoints import CheckpointStore
from backend.services.gemini_state import (
    clear_interaction_id,
    configure_gemini_state,
    get_gemini_state_stats,
    get_previous_interaction_id,
)
from backend.services.observability import build_langchain_config, configure_langfuse, flush_langfuse


class DummyOutput(BaseModel):
    answer: str


def test_stateful_gemini_branches_from_storyboard_and_isolates_key_slots(monkeypatch, tmp_path):
    store = CheckpointStore(tmp_path / "run", "r_state", 142, "python")
    configure_gemini_state(enabled=True, checkpoint_store=store)
    llm_factory.reset_runtime_guards(max_calls=10)
    monkeypatch.setenv("GOOGLE_API_KEY", "key-1")
    monkeypatch.setenv("GOOGLE_API_KEY_2", "key-2")
    monkeypatch.delenv("GROQ_API_KEY", raising=False)

    seen_calls = []

    class FakeModel:
        def __init__(self, provider, model, key, temp, previous_interaction_id=None):
            self.key = key
            self.prev_id = previous_interaction_id

        def with_structured_output(self, schema, include_raw=False):
            def _run(_messages):
                idx = len(seen_calls) + 1
                seen_calls.append((self.key, self.prev_id))
                new_id = f"int_{idx}"
                raw = AIMessage(
                    content='{"answer":"ok"}',
                    response_metadata={"interaction_id": new_id},
                    usage_metadata={
                        "input_tokens": 1000,
                        "output_tokens": 50,
                        "total_tokens": 1050,
                        "input_token_details": {"cache_read": 600 if self.prev_id else 0},
                    },
                )
                return {"raw": raw, "parsed": DummyOutput(answer=new_id), "parsing_error": None}
            return RunnableLambda(_run)

    monkeypatch.setattr(llm_factory, "_build_model", FakeModel)
    prompt = ChatPromptTemplate.from_messages([("system", "sys"), ("human", "{x}")])

    r_solver = llm_factory.invoke_structured(prompt, DummyOutput, {"x": "s"}, agent_name="solver")
    r_teach = llm_factory.invoke_structured(prompt, DummyOutput, {"x": "t"}, agent_name="teaching")
    r_board = llm_factory.invoke_structured(prompt, DummyOutput, {"x": "b"}, agent_name="storyboard")
    r_s1 = llm_factory.invoke_structured(prompt, DummyOutput, {"x": "1"}, agent_name="animator_scene_01")
    r_s2 = llm_factory.invoke_structured(prompt, DummyOutput, {"x": "2"}, agent_name="animator_scene_02")
    r_s1_fix = llm_factory.invoke_structured(prompt, DummyOutput, {"x": "1f"}, agent_name="animator_scene_01")

    assert seen_calls == [
        ("key-1", None),
        ("key-1", "int_1"),  # teaching chains from solver
        ("key-1", "int_2"),  # storyboard chains from teaching
        ("key-1", "int_3"),  # scene 1 branches from storyboard
        ("key-1", "int_3"),  # scene 2 branches from storyboard (NOT polluted by scene 1!)
        ("key-1", "int_4"),  # scene 1 repair chains from scene 1's own interaction
    ]
    assert (r_solver.answer, r_teach.answer, r_board.answer, r_s1.answer, r_s2.answer, r_s1_fix.answer) == (
        "int_1", "int_2", "int_3", "int_4", "int_5", "int_6"
    )
    # Key slot 2 must NOT inherit key slot 1's server-side interaction IDs
    assert get_previous_interaction_id("GOOGLE_API_KEY_2", "animator_scene_01") is None

    # Persisted cleanly in run_state.json for --resume_run
    saved_map = store.state()["gemini_interactions"]
    assert saved_map["GOOGLE_API_KEY"]["storyboard"] == "int_3"
    assert saved_map["GOOGLE_API_KEY"]["animator_scene_01"] == "int_6"

    stats = get_gemini_state_stats()
    assert stats["chained_turns"] == 5
    assert stats["total_cached_tokens"] == 3000

    # Simulate resume in a fresh process reading from CheckpointStore
    configure_gemini_state(enabled=True, checkpoint_store=store)
    assert get_previous_interaction_id("GOOGLE_API_KEY", "storyboard") == "int_3"


def test_expired_interaction_id_auto_reroots_once(monkeypatch, tmp_path):
    store = CheckpointStore(tmp_path / "run_exp", "r_exp", 142, "python")
    store.update_state(gemini_interactions={"GOOGLE_API_KEY": {"solver": "int_stale"}})
    configure_gemini_state(enabled=True, checkpoint_store=store)
    llm_factory.reset_runtime_guards(max_calls=5)
    monkeypatch.setenv("GOOGLE_API_KEY", "key-1")
    monkeypatch.delenv("GROQ_API_KEY", raising=False)

    attempts = []

    class FakeModel:
        def __init__(self, provider, model, key, temp, previous_interaction_id=None):
            self.prev_id = previous_interaction_id

        def with_structured_output(self, schema, include_raw=False):
            def _run(_messages):
                attempts.append(self.prev_id)
                if self.prev_id == "int_stale":
                    raise RuntimeError("404 previous_interaction_id expired or not found")
                raw = AIMessage(
                    content='{"answer":"fresh"}',
                    response_metadata={"interaction_id": "int_fresh"},
                    usage_metadata={"input_tokens": 100, "output_tokens": 10, "total_tokens": 110},
                )
                return {"raw": raw, "parsed": DummyOutput(answer="fresh"), "parsing_error": None}
            return RunnableLambda(_run)

    monkeypatch.setattr(llm_factory, "_build_model", FakeModel)
    prompt = ChatPromptTemplate.from_messages([("system", "s"), ("human", "{x}")])
    res = llm_factory.invoke_structured(prompt, DummyOutput, {"x": "1"}, agent_name="solver")
    assert res.answer == "fresh"
    assert attempts == ["int_stale", None]
    assert get_previous_interaction_id("GOOGLE_API_KEY", "solver") == "int_fresh"


def test_dead_key_circuit_breaker_and_call_budget(monkeypatch):
    configure_gemini_state(enabled=True, checkpoint_store=None)
    llm_factory.reset_runtime_guards(max_calls=3)
    monkeypatch.setenv("GOOGLE_API_KEY", "dead-key")
    monkeypatch.setenv("GOOGLE_API_KEY_2", "good-key")
    monkeypatch.delenv("GROQ_API_KEY", raising=False)

    tried = []

    class FakeModel:
        def __init__(self, provider, model, key, temp, previous_interaction_id=None):
            self.key = key

        def with_structured_output(self, schema, include_raw=False):
            def _run(_messages):
                tried.append(self.key)
                if self.key == "dead-key":
                    raise RuntimeError("429 RESOURCE_EXHAUSTED quota exceeded")
                raw = AIMessage(content='{"answer":"ok"}', response_metadata={"interaction_id": "int_ok"})
                return {"raw": raw, "parsed": DummyOutput(answer="from-good-key"), "parsing_error": None}
            return RunnableLambda(_run)

    monkeypatch.setattr(llm_factory, "_build_model", FakeModel)
    prompt = ChatPromptTemplate.from_messages([("system", "s"), ("human", "{x}")])

    r1 = llm_factory.invoke_structured(prompt, DummyOutput, {"x": "1"}, agent_name="solver")
    assert r1.answer == "from-good-key"
    assert tried == ["dead-key", "good-key"]

    r2 = llm_factory.invoke_structured(prompt, DummyOutput, {"x": "2"}, agent_name="teaching")
    assert r2.answer == "from-good-key"
    assert tried == ["dead-key", "good-key", "good-key"]

    with pytest.raises(RuntimeError, match="budget exhausted"):
        llm_factory.invoke_structured(prompt, DummyOutput, {"x": "3"}, agent_name="storyboard")


def test_non_retryable_schema_error_fails_fast(monkeypatch):
    configure_gemini_state(enabled=False, checkpoint_store=None)
    llm_factory.reset_runtime_guards(max_calls=10)
    monkeypatch.setenv("GOOGLE_API_KEY", "k1")
    monkeypatch.setenv("GOOGLE_API_KEY_2", "k2")
    monkeypatch.delenv("GROQ_API_KEY", raising=False)

    tried = []

    class BoomModel:
        def with_structured_output(self, schema, include_raw=False):
            def _run(_messages):
                tried.append(1)
                raise ValueError("Invalid schema: pydantic validation error")
            return RunnableLambda(_run)

    monkeypatch.setattr(llm_factory, "_build_model", lambda *a, **kw: BoomModel())
    prompt = ChatPromptTemplate.from_messages([("system", "s"), ("human", "{x}")])
    with pytest.raises(ValueError, match="validation error"):
        llm_factory.invoke_structured(prompt, DummyOutput, {"x": "1"}, agent_name="solver")
    assert len(tried) == 1


def test_langfuse_stateful_metadata(monkeypatch):
    monkeypatch.delenv("LANGFUSE_PUBLIC_KEY", raising=False)
    monkeypatch.delenv("LANGFUSE_SECRET_KEY", raising=False)
    status = configure_langfuse("run_state_123", problem_number=142, language="python")
    assert status["active"] is False
    cfg = build_langchain_config(
        "animator_scene_01",
        provider="google",
        model="gemini-helium",
        previous_interaction_id="int_3",
    )
    assert cfg["metadata"]["langfuse_session_id"] == "run_state_123"
    assert cfg["metadata"]["previous_interaction_id"] == "int_3"
    assert "stateful:chained" in cfg["metadata"]["langfuse_tags"]
    flush_langfuse()
