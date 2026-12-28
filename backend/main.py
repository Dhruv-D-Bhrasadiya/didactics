import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

from backend.agents.llm_factory import (
    LLM_PROVIDERS,
    configure_llm,
    configured_providers,
    default_model_for_provider,
)
from backend.configs import (
    DEFAULT_LLM_PROVIDER,
    DEFAULT_MUX_MODE,
    DEFAULT_RENDER_QUALITY,
    DEFAULT_TTS_PROVIDER,
    LLM_FALLBACK_ORDER,
    OUTPUT_DIR,
    TTS_FALLBACK_TO_GTTS,
)
from backend.services.checkpoints import CheckpointStore
from backend.services.langgraph_pipeline import run_langgraph_pipeline
from backend.services.llm_telemetry import set_run_directory
from backend.services.observability import configure_observability, flush_observability
from backend.services.tts import TTS_PROVIDERS, default_tts_options


def _progress(run_id: str, message: str) -> None:
    stamp = datetime.now().strftime("%H:%M:%S")
    print(f"[{stamp}] [{run_id}] {message}", flush=True)


def _prompt_with_default(prompt_text: str, default: str = "") -> str:
    suffix = f" [{default}]" if default else ""
    try:
        raw = input(f"{prompt_text}{suffix}: ").strip()
    except EOFError:
        return default
    return raw or default


def _interactive_configure(args: argparse.Namespace) -> argparse.Namespace:
    """Ask the user for problem, language, LLM provider/model, and TTS provider/model in interactive shells."""
    print("\n=== Didactics Interactive Setup ===", flush=True)
    if args.problem_number is None and not args.resume_run:
        while True:
            raw = _prompt_with_default("LeetCode problem number")
            if raw.isdigit() and int(raw) >= 1:
                args.problem_number = int(raw)
                break
            print("Please enter a valid positive integer.", flush=True)

    if args.lang is None:
        raw_lang = _prompt_with_default("Programming language (python/java/c/c++)", "python").lower()
        if raw_lang not in {"python", "java", "c", "c++"}:
            print(f"Unsupported language '{raw_lang}', defaulting to python.", flush=True)
            raw_lang = "python"
        args.lang = raw_lang

    avail = configured_providers()
    avail_text = ", ".join(avail) if avail else "none detected in .env yet"
    if args.llm_provider is None:
        print(f"Configured LLM keys in .env: {avail_text}", flush=True)
        chosen = _prompt_with_default(
            f"LLM provider ({'/'.join(LLM_PROVIDERS)})",
            DEFAULT_LLM_PROVIDER,
        ).lower()
        args.llm_provider = chosen if chosen in LLM_PROVIDERS else DEFAULT_LLM_PROVIDER

    if args.llm_model is None:
        default_m = default_model_for_provider(args.llm_provider)
        args.llm_model = _prompt_with_default(
            f"Exact LLM model for {args.llm_provider}",
            default_m,
        )

    if args.tts_provider is None:
        chosen_tts = _prompt_with_default(
            f"Audio / TTS provider ({'/'.join(TTS_PROVIDERS)})",
            DEFAULT_TTS_PROVIDER,
        ).lower()
        args.tts_provider = chosen_tts if chosen_tts in TTS_PROVIDERS else DEFAULT_TTS_PROVIDER

    default_tts_model, default_tts_voice = default_tts_options(args.tts_provider)
    if args.tts_provider != "gtts":
        if args.tts_model is None:
            args.tts_model = _prompt_with_default(
                f"TTS model for {args.tts_provider}",
                default_tts_model or "",
            ) or None
        if args.tts_voice is None:
            args.tts_voice = _prompt_with_default(
                f"TTS voice for {args.tts_provider}",
                default_tts_voice or "",
            ) or None

    print("===================================\n", flush=True)
    return args


def execute_full_pipeline(
    problem_number: int | None,
    language: str = "python",
    voice_provider: str = DEFAULT_TTS_PROVIDER,
    *,
    llm_provider: str = DEFAULT_LLM_PROVIDER,
    llm_model: str | None = None,
    fallback_order: list[str] | None = None,
    tts_model: str | None = None,
    tts_voice: str | None = None,
    fallback_to_gtts: bool = TTS_FALLBACK_TO_GTTS,
    quality: str = DEFAULT_RENDER_QUALITY,
    mux_mode: str = DEFAULT_MUX_MODE,
    max_retries: int = 3,
    max_solver_retries: int = 2,
    resume_run: str | None = None,
) -> dict:
    if resume_run:
        run_id = resume_run
        run_dir = (OUTPUT_DIR / run_id).resolve()
        state_file = run_dir / "run_state.json"
        if not state_file.exists():
            raise FileNotFoundError(f"No resumable run state found for {run_dir}.")
        saved_state = json.loads(state_file.read_text(encoding="utf-8"))
        problem_number = problem_number or int(saved_state["problem_number"])
        language = saved_state.get("language", language)
        voice_provider = saved_state.get("voice_provider", voice_provider)
        llm_provider = saved_state.get("llm_provider", llm_provider)
        llm_model = saved_state.get("llm_model", llm_model)
        tts_model = saved_state.get("tts_model", tts_model)
        tts_voice = saved_state.get("tts_voice", tts_voice)
        mux_mode = saved_state.get("mux_mode", mux_mode)
    else:
        if problem_number is None:
            raise ValueError("problem_number is required unless --resume_run is supplied.")
        run_id = f"{datetime.now().strftime('%Y%m%d_%H%M%S')}_{problem_number:04d}_{language.lower()}"
        run_dir = (OUTPUT_DIR / run_id).resolve()

    run_dir.mkdir(parents=True, exist_ok=True)
    set_run_directory(run_dir)

    llm_cfg = configure_llm(
        provider=llm_provider,
        model=llm_model,
        fallback_order=fallback_order if fallback_order is not None else LLM_FALLBACK_ORDER,
    )
    obs = configure_observability(
        run_id=run_id,
        problem_number=problem_number,
        language=language,
        metadata={
            "llm_provider": llm_cfg["primary_provider"],
            "llm_model": llm_cfg["model_override"] or default_model_for_provider(llm_cfg["primary_provider"]),
            "tts_provider": voice_provider,
        },
    )

    checkpoints = CheckpointStore(run_dir, run_id, problem_number, language)
    checkpoints.update_state(
        voice_provider=voice_provider,
        tts_model=tts_model,
        tts_voice=tts_voice,
        llm_provider=llm_cfg["primary_provider"],
        llm_model=llm_cfg["model_override"],
        llm_fallback_order=llm_cfg["fallback_order"],
        mux_mode=mux_mode,
        observability=obs,
    )

    try:
        state = checkpoints.state()
        if state.get("status") == "completed":
            _progress(run_id, "Run is already completed; returning saved artifacts.")
            quality_rep = checkpoints.load_json("quality_report") or {}
            mux_rep = checkpoints.load_json("mux_manifest") or {}
            return {
                "run_id": run_id,
                "run_dir": str(run_dir),
                "media_dir": str(run_dir / "media"),
                "manim_source": str(run_dir / "solution_video.py"),
                "review": str(run_dir / "agents" / "review.json"),
                "tracer": str(run_dir / "agents" / "tracer.json"),
                "video": mux_rep.get("final_video_path") or quality_rep.get("video_check", {}).get("video_path"),
            }

        _progress(
            run_id,
            f"Starting LangGraph pipeline | LLM={llm_cfg['primary_provider']} "
            f"(model={llm_cfg['model_override'] or default_model_for_provider(llm_cfg['primary_provider'])}, "
            f"fallbacks={llm_cfg['fallback_order']}) | TTS={voice_provider} | "
            f"LangSmith={obs['langsmith_active']} | Langfuse={obs['langfuse_active']}",
        )

        final_state = run_langgraph_pipeline(
            checkpoints,
            {
                "run_id": run_id,
                "run_dir": str(run_dir),
                "problem_number": int(problem_number),
                "language": language,
                "voice_provider": voice_provider,
                "tts_model": tts_model,
                "tts_voice": tts_voice,
                "fallback_to_gtts": fallback_to_gtts,
                "quality": quality,
                "mux_mode": mux_mode,
                "max_retries": max_retries,
                "max_solver_retries": max_solver_retries,
            },
        )

        if final_state.get("status") != "completed":
            raise RuntimeError(final_state.get("error") or "Pipeline ended without QA approval.")

        return {
            "run_id": run_id,
            "run_dir": str(run_dir),
            "media_dir": str(run_dir / "media"),
            "manim_source": str(run_dir / "solution_video.py"),
            "tracer": str(run_dir / "agents" / "tracer.json"),
            "pedagogy": str(run_dir / "agents" / "pedagogy.json"),
            "script": str(run_dir / "agents" / "script.json"),
            "review": str(run_dir / "agents" / "review.json"),
            "mux_manifest": str(run_dir / "media" / "mux_manifest.json"),
            "video": final_state.get("final_video"),
            "quality_report": final_state.get("quality_report"),
        }
    except Exception as exc:
        current = checkpoints.state().get("current_stage", "unknown")
        checkpoints.mark_failed(str(exc), stage=current)
        _progress(run_id, f"FAILED in stage '{current}': {exc}")
        raise
    finally:
        flush_observability()


def main():
    parser = argparse.ArgumentParser(
        description="Didactics — LeetCode-to-Animation LangGraph Pipeline."
    )
    parser.add_argument("--problem_number", type=int, default=None, help="LeetCode problem number.")
    parser.add_argument("--lang", default=None, choices=["python", "java", "c", "c++"], help="Target language.")
    parser.add_argument("--llm_provider", default=None, choices=list(LLM_PROVIDERS), help="Primary LLM provider (default: gemini).")
    parser.add_argument("--llm_model", default=None, help="Exact LLM model override for the primary provider.")
    parser.add_argument("--fallback_llm", default=None, help="Comma-separated LLM fallback order, e.g. gemini,groq,openai.")
    parser.add_argument("--tts_provider", "--voice_provider", dest="tts_provider", default=None, choices=list(TTS_PROVIDERS), help="Audio TTS provider (default: gtts).")
    parser.add_argument("--tts_model", default=None, help="Exact TTS model override.")
    parser.add_argument("--tts_voice", default=None, help="Exact TTS voice ID/name override.")
    parser.add_argument("--no_tts_fallback", action="store_true", help="Disable automatic fallback to gTTS.")
    parser.add_argument("--quality", default=DEFAULT_RENDER_QUALITY, choices=["ql", "qm", "qh", "qk"], help="Manim render quality.")
    parser.add_argument("--mux_mode", default=DEFAULT_MUX_MODE, choices=["external", "manim_embedded"], help="Audio mux mode (default: external ffmpeg mux).")
    parser.add_argument("--max_retries", type=int, default=3, help="Max Vision QA repair attempts.")
    parser.add_argument("--max_solver_retries", type=int, default=2, help="Max deterministic tracer repair attempts.")
    parser.add_argument("--resume_run", type=str, default=None, help="Resume an existing run from its durable checkpoint.")
    parser.add_argument("--non_interactive", action="store_true", help="Skip interactive prompts and use defaults.")
    args = parser.parse_args()

    if not args.non_interactive and sys.stdin.isatty() and (
        (args.problem_number is None and not args.resume_run)
        or args.llm_provider is None
        or args.tts_provider is None
    ):
        args = _interactive_configure(args)

    fallback_order = (
        [item.strip().lower() for item in args.fallback_llm.split(",") if item.strip()]
        if args.fallback_llm
        else None
    )

    artifacts = execute_full_pipeline(
        args.problem_number,
        language=args.lang or "python",
        voice_provider=args.tts_provider or DEFAULT_TTS_PROVIDER,
        llm_provider=args.llm_provider or DEFAULT_LLM_PROVIDER,
        llm_model=args.llm_model,
        fallback_order=fallback_order,
        tts_model=args.tts_model,
        tts_voice=args.tts_voice,
        fallback_to_gtts=not args.no_tts_fallback,
        quality=args.quality,
        mux_mode=args.mux_mode,
        max_retries=args.max_retries,
        max_solver_retries=args.max_solver_retries,
        resume_run=args.resume_run,
    )
    print("\nPipeline complete:", flush=True)
    for key, value in artifacts.items():
        print(f" - {key}: {value}", flush=True)


if __name__ == "__main__":
    main()
