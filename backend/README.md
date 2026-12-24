# Didactics — LeetCode-to-Animation Pipeline

Didactics turns a LeetCode problem into a narrated, algorithm-aware Manim lesson. The existing solver, teaching, storyboard, animator, and review agents remain the only agents; supporting schemas, utilities, visual components, and the pipeline orchestrator coordinate them.

## Setup

From the repository root:

```bash
python -m venv .venv
# Activate the environment, then:
pip install -r backend/requirements.txt
cp backend/.env.example backend/.env
```

Install FFmpeg (including ffprobe) and the system dependencies required by Manim. Add at least one Google API key to backend/.env. Google is the default provider.

## Run

```bash
python -m backend.main --problem_number 142 --lang python --voice_provider elevenlabs
```

Supported languages: Python, Java, C, C++, and JavaScript. Supported voice providers: ElevenLabs and gTTS.

## Resume a failed or interrupted run

Every run is stored under output/<run_id>. Stage artifacts, schema versions, checksums, and the latest checkpoint are persisted.

```bash
python -m backend.main --resume_run 20261224_214800_0142_python
```

Resume reuses completed solver, teaching, storyboard, and audio artifacts. Existing scene audio is regenerated only when missing. A saved animation source is reused when possible; review/render feedback targets scene-level repair. The run state is written to run_state.json and artifact versions to artifact_manifest.json.

## Provider fallback and observability

Configure any number of keys using GOOGLE_API_KEY, GOOGLE_API_KEY_2, GOOGLE_API_KEY_3, and so on, plus GROQ_API_KEY, GROQ_API_KEY_2, etc. The runtime tries every configured Google key in numeric order first, then every Groq key. It rotates on quota/credit exhaustion, rate limits, overload, busy/unavailable responses, and transient network/server errors. Keys are never written to telemetry.

Per-call JSONL telemetry is written to output/telemetry/agent_metrics.jsonl. It records agent, provider, model, key slot, input/output/total tokens, provider-reported thinking/reasoning tokens, LLM call count, tool names, TTFT, average ITL, TPOT, and generation latency. Thinking/reasoning metrics are only populated when the provider exposes them; unsupported values remain zero/null rather than being fabricated.

## Voice and alignment

ElevenLabs uses character alignment from its timestamp endpoint and converts it into word-level start/end times. gTTS does not expose word alignment; Didactics stores clearly labeled proportional word-time estimates for gTTS so animation can still be timed, but these are not forced-alignment timestamps. Pronunciation substitutions are reversible and the manifest preserves original_text, tts_text, and the applied changes. Audio files pass existence, duration, and optional FFmpeg silence checks. Individual scenes can be regenerated with regenerate_scene_audio.

## Fixed visual identity

- Background: pitch black #000000.
- Data structures: exact white #FFFFFF.
- Code: manim-code-blocks-redux CodeBlock with its One Dark Pro / VS Code-like syntax colors.
- Dry run: yellow #FACC15 current state; green #22C55E confirmed state; red #EF4444 rejected state.

Reusable node, pointer, state badge, and code-block helpers live in backend/assets/manim_components.py. The storyboard chooses the data structure based on the actual algorithm rather than assuming a linked list or any single problem.

## Review and quality gates

One Review Agent evaluates source artifacts and rendered output. Deterministic checks validate Python syntax, required scene methods, code-block/audio integration, audio file/timestamp integrity, Manim render success, and MP4 metadata through ffprobe. FFmpeg extracts up to five evenly distributed rendered frames and sends those images to the same Review Agent for visual inspection. Review issues carry severity and artifact evidence. Approval is blocked by critical failures, critical/major issues, failed required checks, or any applicable score below 7.

Frame sampling is a visual spot-check rather than exhaustive frame-by-frame inspection or a replacement for listening-based audio review.
