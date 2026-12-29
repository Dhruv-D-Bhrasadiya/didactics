# Didactics — LeetCode-to-Animation Pipeline

Didactics turns a LeetCode problem into a narrated, algorithm-aware Manim lesson using your **original 5 agents** (`solver`, `teaching`, `storyboard`, `animator`, `review`), their restored schemas and prompts, **Langfuse v5** observability, **server-side stateful Gemini Interactions API caching** (`store=True` + `previous_interaction_id`), improved **animator & review quality**, and **durable LangGraph `resume_run`**.

## Setup

From the repository root:

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r backend/requirements.txt
cp backend/.env.example backend/.env
```

Install Manim system dependencies and FFmpeg (including `ffprobe`). Configure `GOOGLE_API_KEY` (and optional `GROQ_API_KEY`, `ELEVENLABS_API_KEY`, and `LANGFUSE_*` keys) in `backend/.env`.

## Run

```bash
python -m backend.main --problem_number 142 --lang python --voice_provider gtts
```

## Resume (Durable LangGraph)

```bash
# Auto-resume from exact failed/interrupted stage (restores completed animator scenes, stateful Gemini IDs, and valid renders)
python -m backend.main --resume_run 20261224_214800_0142_python

# Jump straight into animator, render, or review
python -m backend.main --resume_run 20261224_214800_0142_python --from_stage animator --repair_scenes 2,4
python -m backend.main --resume_run 20261224_214800_0142_python --from_stage review

# Disable stateful Gemini chaining or adjust per-run API call guardrail
python -m backend.main --problem_number 142 --no_gemini_state --max_llm_calls 25
```

## What's Inside

- **Original 5 agents, schemas & prompts** restored from `a68b6d1`.
- **Stateful Gemini Interactions API caching** (`backend/services/gemini_state.py`, `backend/agents/llm_factory.py`): uses `ChatGoogleGenerativeAI(..., use_interactions_api=True, store=True)` with a branched `previous_interaction_id` tree (`solver -> teaching -> storyboard`, then each `animator_scene_XX` and `review` branches off `storyboard` and chains repairs off its own ID). Interaction IDs are isolated per API key slot, persisted inside `output/<run_id>/run_state.json` (no SQLite LLM cache), and automatically re-rooted if expired on Google's servers. Server-side `cached_tokens` (`cache_read`) are logged in `telemetry.jsonl`.
- **Langfuse v5 observability** (`backend/services/observability.py`): traces every live LLM call with `langfuse_session_id = run_id`, tags, `previous_interaction_id` metadata, and zero duplicate spans.
- **Quota-exhaustion protections** (`backend/agents/llm_factory.py`): per-run call budget (`MAX_LLM_CALLS_PER_RUN`), dead-key circuit breaker (skips 429/401/403 keys for the rest of the run), fail-fast on non-retryable schema/token errors, and zero-token deterministic failure review when syntax/render fails.
- **Improved animator & review** (`animator_agent.py`, `manim_components.py`, `quality_checks.py`, `review_agent.py`): zone-aware reusable Manim helpers, compact beat-aligned audio summaries, exact `audio_path` binding, deprecated Manim API checks, scene-mapped keyframe extraction, Pillow blank/edge-clip checks, and AV truncation checks.
- **Durable LangGraph workflow** (`backend/services/langgraph_pipeline.py`): SQLite graph checkpointer (`output/<run_id>/langgraph_state.sqlite`) strictly for LangGraph `resume_run` state persistence, plus source-hash render caching and targeted per-scene repair routing.
