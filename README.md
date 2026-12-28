# Didactics — AI LeetCode Animation Agent

Didactics converts a LeetCode problem number into a verified, narrated, Manim-rendered educational video using a resumable **LangGraph** multi-agent pipeline with **LangSmith** and **Langfuse** observability.

## Pipeline Architecture

```mermaid
flowchart TD
    IN[LeetCode Problem Fetch] --> SOL[Solver Agent]
    SOL --> TR[Deterministic Tracer Sandbox<br/>Python / Java / C / C++]
    TR -->|Failed & retries left| SOL
    TR -->|Verified| PED[Pedagogy / Story Planner Agent]
    PED --> SCR[Script Writer Agent]
    SCR --> VD[Visual Director / Storyboard<br/>Component catalog + single-scene repair]
    VD --> PM[Parallel Media Stage]
    subgraph PM[Parallel Media Production]
        TTS[TTS: gTTS / ElevenLabs / OpenAI / Gemini]
        SB[Scene Builder<br/>Parallel per-scene Manim methods]
    end
    PM --> REN[Isolated Per-Scene Manim Render<br/>Caches passing clips]
    REN --> MUX[Audio Mixer & Final Mux<br/>ffmpeg loudnorm + tpad/apad + SRT/VTT]
    MUX --> QA[Vision QA Critic<br/>Per-scene keyframes + Pillow checks + tickets]
    QA -->|Approved & gates pass| DONE([Final MP4 + Manifest])
    QA -->|Repair ticket| ROUTER{Route to stage}
    ROUTER -->|solver| SOL
    ROUTER -->|storyboard| VD
    ROUTER -->|script_writer| SCR
    ROUTER -->|audio / animator| PM
```

## Features Implemented

- **Canonical LeetCode Input (`backend/services/leetcode_source.py`)**: Untouched authoritative problem fetcher.
- **Deterministic Tracer Sandbox (`backend/services/deterministic_tracer.py`)**: Compiles and executes every solver approach against both problem examples and solver-generated edge cases in **Python, Java, C, and C++**, with isolated temp directories, timeouts, resource limits, and Python `sys.settrace` execution snapshots. Automatically routes failures back to the Solver Agent.
- **Split Pedagogy & Script Agents**:
  - `pedagogy_agent.py` designs the canonical learning arc (objectives, prerequisites, invariants, misconceptions/corrections, prediction moments, beat outlines, trace references).
  - `script_writer_agent.py` converts the approved plan into natural, TTS-ready narration scripts (operators spoken as words, pacing cues, pronunciation hints) and composes `TeachingOutput`.
- **Multi-Provider TTS (`backend/services/tts.py`)**: Supports **gTTS** (default), **ElevenLabs** (with character-to-word alignment), **OpenAI TTS** (`gpt-4o-mini-tts`), and **Gemini TTS** (`gemini-2.5-flash-preview-tts`), with configurable model/voice overrides, pronunciation normalization, MP3/WAV validation, automatic fallback to gTTS, and per-scene checkpointing.
- **Visual Director & Reusable Manim Component Library**:
  - Pure-Python catalog (`manim_catalog.py`) + rich Manim primitives (`manim_components.py`): layout zones (`title_bar`, `left_canvas`, `full_canvas`, `right_code_panel`, `state_tray`, `bottom_banner`), `make_array`, `make_linked_list`, `make_stack`, `make_queue`, `make_hash_map`, `make_hash_set`, `make_matrix`, `make_tree`, `make_graph`, `stack_pointers`, `make_code_block`, `highlight_code_line`, `make_complexity_card`, `make_comparison_table`, `safe_text`, `fit_in_zone`, and `sync_wait_until`.
  - Visual Director performs targeted single-scene validation repairs instead of discarding the whole storyboard.
  - Scene Builder generates scenes in parallel (`ThreadPoolExecutor`), validates syntax/imports per scene, and renders isolated per-scene Manim wrappers (`Scene01`, `Scene02`, ...) so a failure in one scene never invalidates or regenerates other scenes.
- **Audio Mixer & Final Mux (`backend/services/audio_mixer.py`)**: Normalizes narration loudness (`loudnorm`), prevents audio truncation by cloning the last frame (`tpad`) when video is shorter than narration, generates synchronized **SRT & VTT subtitles**, and concatenates per-scene clips into `final_lesson.mp4` with `mux_manifest.json`.
- **Enhanced Vision QA Critic (`backend/agents/review_agent.py`, `backend/services/quality_checks.py`)**: Extracts start/mid/end keyframes per scene clip, runs deterministic Pillow pixel checks (blank/all-black frame, frozen frame, edge-clipping warning) and AV drift checks, supports **Gemini and OpenAI** vision review, and emits targeted `RepairTicket` items routed straight to the offending stage/scene.
- **Configurable LLM Factory & Observability**: Default LLM is **Gemini**, default fallback is **Groq** (then **OpenAI**, optional **Anthropic**), with multi-key rotation (`_2`, `_3`, ...). Integrated with **LangGraph**, **LangSmith**, **Langfuse**, and local `telemetry.jsonl`.

## Prerequisites

- **Python 3.10+** (recommended: 3.12)
- **System compilers/runtimes** for the deterministic tracer:
  - `python3` (always required)
  - `gcc` (for C)
  - `g++` (for C++)
  - `javac` and `java` JDK (for Java)
- **Manim Community** system dependencies (Cairo, Pango, LaTeX optional)
- **FFmpeg & ffprobe** (required for audio normalization, frame extraction, subtitle muxing, and final MP4 concatenation)

### macOS (Homebrew)
```bash
brew install ffmpeg cairo pango pkg-config gcc openjdk
```

### Ubuntu / Debian
```bash
sudo apt-get update && sudo apt-get install -y ffmpeg libcairo2-dev libpango1.0-dev pkg-config gcc g++ default-jdk
```

## Setup

From the repository root:

```bash
python -m venv .venv
source .venv/bin/activate   # On Windows: .venv\Scripts\activate
pip install -r backend/requirements.txt
cp backend/.env.example backend/.env
```

Edit `backend/.env` and configure your API keys:

| Variable | Purpose | Default |
|---|---|---|
| `GOOGLE_API_KEY` (`_2`, `_3`, ...) | Gemini LLM (default), Vision QA, Gemini TTS | Required for Gemini |
| `GEMINI_MODEL` | Default Gemini chat model | `gemini-2.5-flash` |
| `GROQ_API_KEY` (`_2`, ...) | Groq LLM fallback | Optional (recommended fallback) |
| `GROQ_MODEL` | Default Groq model | `openai/gpt-oss-120b` |
| `OPENAI_API_KEY` (`_2`, ...) | OpenAI LLM fallback, Vision QA, OpenAI TTS | Optional |
| `OPENAI_MODEL` | Default OpenAI chat model | `gpt-4o-mini` |
| `ANTHROPIC_API_KEY` | Optional Claude LLM provider | Optional |
| `ELEVENLABS_API_KEY` | ElevenLabs TTS with word alignment | Optional |
| `OPENAI_TTS_MODEL` / `OPENAI_TTS_VOICE` | OpenAI TTS config | `gpt-4o-mini-tts` / `alloy` |
| `GEMINI_TTS_MODEL` / `GEMINI_TTS_VOICE` | Gemini TTS config | `gemini-2.5-flash-preview-tts` / `Kore` |
| `DEFAULT_LLM_PROVIDER` | Primary LLM provider | `gemini` |
| `LLM_FALLBACK_ORDER` | Fallback sequence | `gemini,groq,openai` |
| `DEFAULT_TTS_PROVIDER` | Default audio provider | `gtts` |
| `LANGSMITH_TRACING` / `LANGSMITH_API_KEY` / `LANGSMITH_PROJECT` | LangSmith tracing | `false` / blank / `didactics` |
| `LANGFUSE_ENABLED` / `LANGFUSE_PUBLIC_KEY` / `LANGFUSE_SECRET_KEY` / `LANGFUSE_HOST` | Langfuse observability | `false` / blank / `https://cloud.langfuse.com` |
| `TRACER_TIMEOUT_SECONDS` | Per-case sandbox timeout | `5.0` |
| `ANIMATOR_MAX_WORKERS` | Parallel scene builder workers | `3` |
| `MUX_MODE` | `external` (ffmpeg mux) or `manim_embedded` | `external` |

## Running Didactics

### Interactive Mode (prompts for problem, language, LLM provider/model, TTS provider/model)
```bash
python -m backend.main
```

### Non-Interactive CLI Mode
```bash
# Default: Gemini LLM (Groq fallback) + gTTS audio + external ffmpeg mux
python -m backend.main --problem_number 1 --lang python --non_interactive

# Specify exact LLM provider/model and OpenAI TTS
python -m backend.main \
  --problem_number 142 \
  --lang c++ \
  --llm_provider gemini \
  --llm_model gemini-2.5-flash \
  --fallback_llm gemini,groq,openai \
  --tts_provider openai \
  --tts_model gpt-4o-mini-tts \
  --tts_voice alloy \
  --quality qm \
  --non_interactive

# Gemini TTS or ElevenLabs
python -m backend.main --problem_number 1 --lang java --tts_provider gemini --non_interactive
python -m backend.main --problem_number 1 --lang c --tts_provider elevenlabs --non_interactive
```

### Resume an Interrupted Run
Every run is stored under `output/<run_id>/` with durable per-stage checkpoints (`agents/solver.json`, `agents/tracer.json`, `agents/pedagogy.json`, `agents/script.json`, `agents/teaching.json`, `agents/storyboard.json`, `agents/animator.json`, `agents/review.json`, `audio/`, `media/mux_manifest.json`, `telemetry.jsonl`, `run_state.json`).

```bash
python -m backend.main --resume_run 20261228_120000_0001_python --non_interactive
```

## Running Tests

```bash
pytest -q
```

The live LeetCode network test is opt-in:
```bash
RUN_LEETCODE_INTEGRATION=1 pytest backend/test/test_leetcode_source.py
```

## Output Layout

```text
output/<run_id>/
├── run_state.json
├── telemetry.jsonl
├── solution_video.py
├── scene_wrappers/
│   ├── scene_01_wrapper.py
│   └── scene_02_wrapper.py
├── agents/
│   ├── solver.json
│   ├── tracer.json
│   ├── pedagogy.json
│   ├── script.json
│   ├── teaching.json
│   ├── storyboard.json
│   ├── animator.json
│   └── review.json
├── audio/lc_XXXX/
│   ├── scene_01.mp3
│   └── scene_02.mp3
└── media/
    ├── muxed_scenes/
    ├── review_frames/
    ├── mux_manifest.json
    ├── subtitles.srt
    ├── subtitles.vtt
    └── final_lesson.mp4
```
