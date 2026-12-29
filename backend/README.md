# Didactics — LeetCode-to-Animation Pipeline

Didactics turns a LeetCode problem into a narrated, algorithm-aware Manim lesson. It uses the existing solver, teaching, storyboard, animator, and review agents. No agents are added or removed.

## Setup

From the repository root:

    python -m venv .venv
    pip install -r backend/requirements.txt
    cp backend/.env.example backend/.env

Install Manim system dependencies and FFmpeg (including ffprobe). Configure at least one Google API key in backend/.env.

## Run

    python -m backend.main --problem_number 142 --lang python --voice_provider elevenlabs

Supported languages: Python, Java, C, C++, and JavaScript. Supported voice providers: ElevenLabs and gTTS.

## Resume

    python -m backend.main --resume_run 20261224_214800_0142_python

Every run is self-contained under output/<run_id>. Telemetry, audio, generated Manim media, scene code, agent outputs, quality reports, and the single mutable run_state.json are saved inside that run directory. Agent output files are stable: agents/solver.json, agents/teaching.json, agents/storyboard.json, agents/animator.json, and agents/review.json. Each is overwritten atomically as progress is made; no timestamped past-agent copies or versioned artifact directories are created.

The animator checkpoints each completed scene method into agents/animator.json. Audio synthesis checkpoints the manifest after each completed scene. Resuming after an interruption reuses completed scene methods and audio files and continues with the first missing or explicitly flagged scene. Solver, teaching, and storyboard outputs are reused when present.

## Animator and visual quality

The existing Animator Agent returns one structured response per scene containing both its layout/animation plan and Python implementation. This removes the separate planner call. Scene transitions clear all Manim objects before and after each scene so objects from earlier scenes cannot remain over later titles, code panels, or diagrams.

The visual contract is fixed: pitch-black #000000 background, white #FFFFFF data structures, One Dark Pro code syntax, yellow #FACC15 current state, green #22C55E confirmed state, and red #EF4444 rejected state. Shared visual helpers live under backend/services; there is no assets directory.

## Telemetry and provider fallback

Each run writes telemetry.jsonl directly inside its run directory. It records agent, provider, model, key slot, input/output/total tokens, provider-reported thinking/reasoning tokens, tool names, TTFT, average ITL, TPOT, and generation latency. Thinking/reasoning metrics are only populated when the provider exposes them.

Configure GOOGLE_API_KEY, GOOGLE_API_KEY_2, GOOGLE_API_KEY_3, and so on, plus GROQ_API_KEY, GROQ_API_KEY_2, etc. The runtime tries Google keys in numeric order first, then Groq keys.

## Voice and alignment

ElevenLabs character alignment is converted to word-level start/end times. gTTS does not expose word alignment, so its word timings are labeled proportional estimates rather than forced alignment. Pronunciation substitutions preserve the original and normalized narration in the audio manifest.

## Review

The existing Review Agent is called after every syntax/render attempt, including failed attempts, so it can report source and render diagnostics even when no video was produced. On successful renders, up to five sampled frames are sent for visual inspection. This is a spot-check, not exhaustive frame-by-frame review.
