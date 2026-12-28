from backend.agents import llm_factory
from backend.services.observability import configure_observability, flush_observability, observability_status


def test_llm_factory_respects_primary_model_and_fallback_order(monkeypatch):
    monkeypatch.setenv("GOOGLE_API_KEY", "g1")
    monkeypatch.setenv("GOOGLE_API_KEY_2", "g2")
    monkeypatch.setenv("GROQ_API_KEY", "q1")
    monkeypatch.setenv("OPENAI_API_KEY", "o1")

    cfg = llm_factory.configure_llm(provider="groq", model="llama-custom", fallback_order=["gemini", "openai"])
    assert cfg["primary_provider"] == "groq"
    assert cfg["model_override"] == "llama-custom"
    assert cfg["fallback_order"] == ["groq", "gemini", "openai"]

    chain = llm_factory._providers()
    assert [c[0] for c in chain] == ["groq", "gemini", "gemini", "openai"]
    assert chain[0][1] == "llama-custom"

    vision_chain = llm_factory._providers(vision_only=True)
    assert [c[0] for c in vision_chain] == ["gemini", "gemini", "openai"]

    # Reset back to default gemini
    llm_factory.configure_llm(provider="gemini", model=None, fallback_order=["gemini", "groq", "openai"])


def test_observability_noops_cleanly_when_disabled(monkeypatch):
    monkeypatch.delenv("LANGSMITH_API_KEY", raising=False)
    monkeypatch.delenv("LANGFUSE_PUBLIC_KEY", raising=False)
    monkeypatch.delenv("LANGFUSE_SECRET_KEY", raising=False)
    monkeypatch.setenv("LANGSMITH_TRACING", "false")
    monkeypatch.setenv("LANGFUSE_ENABLED", "false")

    status = configure_observability("test_run", problem_number=1, language="python")
    assert status["langsmith_active"] is False
    assert status["langfuse_active"] is False
    assert observability_status()["langfuse_active"] is False
    flush_observability()
