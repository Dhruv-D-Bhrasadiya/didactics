# Didactics Backend

See the root [README.md](../README.md) for full architecture, environment configuration, prerequisites, and CLI usage.

## Quick Commands

```bash
# Install dependencies
pip install -r backend/requirements.txt
cp backend/.env.example backend/.env

# Interactive run (prompts for LLM + audio model with defaults)
python -m backend.main

# Direct run (defaults: gemini LLM with groq fallback, gtts audio, external ffmpeg mux)
python -m backend.main --problem_number 1 --lang python --non_interactive

# Resume a run
python -m backend.main --resume_run <run_id> --non_interactive

# Run test suite
pytest -q
```

## Key Modules

- `backend/main.py` — Interactive/CLI entrypoint.
- `backend/services/langgraph_pipeline.py` — Stateful LangGraph orchestration and conditional repair routing.
- `backend/services/deterministic_tracer.py` — Isolated code sandbox verifying Python, Java, C, and C++ solutions and solver edge cases.
- `backend/agents/pedagogy_agent.py` & `backend/agents/script_writer_agent.py` — Split instructional planning and TTS-ready script generation.
- `backend/services/tts.py` — gTTS, ElevenLabs, OpenAI TTS, and Gemini TTS with fallback and alignment metadata.
- `backend/services/manim_catalog.py` & `backend/services/manim_components.py` — Zone-aware reusable Manim component library.
- `backend/agents/storyboard_agent.py` & `backend/agents/animator_agent.py` — Visual Director and parallel, isolated per-scene builder.
- `backend/services/audio_mixer.py` — Non-truncating ffmpeg audio normalization, SRT/VTT captioning, and final MP4 muxing.
- `backend/services/quality_checks.py` & `backend/agents/review_agent.py` — Per-scene keyframe extraction, Pillow checks, Gemini/OpenAI vision review, and repair ticket routing.
- `backend/services/observability.py` — LangSmith, Langfuse, and local JSONL telemetry.
