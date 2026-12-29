import argparse
import json
from datetime import datetime

from backend.agents.llm_factory import get_runtime_guard_stats, reset_runtime_guards
from backend.configs import GEMINI_STATEFUL_CACHE, MAX_LLM_CALLS_PER_RUN, OUTPUT_DIR
from backend.services.checkpoints import CheckpointStore
from backend.services.gemini_state import configure_gemini_state, get_gemini_state_stats
from backend.services.langgraph_pipeline import run_langgraph_pipeline
from backend.services.llm_telemetry import set_run_directory
from backend.services.observability import configure_langfuse, flush_langfuse


def _progress(run_id: str, message: str) -> None:
    stamp = datetime.now().strftime("%H:%M:%S")
    print(f"[{stamp}] [{run_id}] {message}", flush=True)


def execute_full_pipeline(
    problem_number: int | None,
    language: str = "python",
    voice_provider: str = "gtts",
    max_retries: int = 3,
    resume_run: str | None = None,
    from_stage: str = "auto",
    repair_scenes: list[int] | None = None,
    gemini_stateful_cache: bool = GEMINI_STATEFUL_CACHE,
    max_llm_calls: int = MAX_LLM_CALLS_PER_RUN,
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
    else:
        if problem_number is None:
            raise ValueError("problem_number is required unless --resume_run is supplied.")
        run_id = f"{datetime.now().strftime('%Y%m%d_%H%M%S')}_{problem_number:04d}_{language.lower()}"
        run_dir = (OUTPUT_DIR / run_id).resolve()

    run_dir.mkdir(parents=True, exist_ok=True)
    set_run_directory(run_dir)
    checkpoints = CheckpointStore(run_dir, run_id, problem_number, language)
    checkpoints.update_state(voice_provider=voice_provider)
    configure_gemini_state(enabled=gemini_stateful_cache, checkpoint_store=checkpoints)
    reset_runtime_guards(max_calls=max_llm_calls, run_dir=run_dir)
    langfuse_info = configure_langfuse(
        run_id,
        problem_number=problem_number,
        language=language,
        metadata={
            "resumed": bool(resume_run),
            "from_stage": from_stage,
            "gemini_stateful_cache": gemini_stateful_cache,
        },
    )

    script_path = run_dir / "solution_video.py"
    media_dir = run_dir / "media"

    try:
        state = checkpoints.state()
        if state.get("status") == "completed" and from_stage == "auto" and not repair_scenes:
            _progress(run_id, "Run is already completed; returning saved artifacts.")
            quality = checkpoints.load_json("quality_report") or {}
            return {
                "run_id": run_id,
                "run_dir": str(run_dir),
                "media_dir": str(media_dir),
                "manim_source": str(script_path),
                "review": str(run_dir / "agents" / "review.json"),
                "video": quality.get("video_check", {}).get("video_path"),
                "gemini_state": get_gemini_state_stats(),
                "llm_guards": get_runtime_guard_stats(),
            }

        _progress(
            run_id,
            f"Starting/resuming LangGraph pipeline "
            f"(langfuse={langfuse_info.get('active')}, gemini_stateful={gemini_stateful_cache}, "
            f"max_llm_calls={max_llm_calls}, from_stage={from_stage}).",
        )
        final_state = run_langgraph_pipeline(
            checkpoints,
            problem_number=int(problem_number),
            language=language,
            voice_provider=voice_provider,
            max_retries=max_retries,
            from_stage=from_stage,
            repair_scenes=repair_scenes,
        )
        if final_state.get("status") != "completed":
            raise RuntimeError(final_state.get("error") or "Rendering/review did not pass.")

        return {
            "run_id": run_id,
            "run_dir": str(run_dir),
            "media_dir": str(media_dir),
            "manim_source": str(script_path),
            "review": str(run_dir / "agents" / "review.json"),
            "video": final_state.get("video_path"),
            "quality_report": final_state.get("quality_report"),
            "gemini_state": get_gemini_state_stats(),
            "llm_guards": get_runtime_guard_stats(),
        }
    except Exception as exc:
        current = checkpoints.state().get("current_stage", "unknown")
        checkpoints.mark_failed(str(exc), stage=current)
        _progress(run_id, f"FAILED in stage '{current}': {exc}")
        raise
    finally:
        flush_langfuse()


def main():
    parser = argparse.ArgumentParser(
        description="Generate a LeetCode teaching video with LangGraph resumable checkpoints, Langfuse, and stateful Gemini Interactions API caching."
    )
    parser.add_argument("--problem_number", type=int, help="LeetCode problem number.")
    parser.add_argument("--lang", default="python", choices=["python", "java", "c", "c++", "javascript"])
    parser.add_argument("--voice_provider", default="gtts", choices=["gtts", "elevenlabs"])
    parser.add_argument("--max_retries", type=int, default=3, help="Review/repair attempts allowed for this invocation.")
    parser.add_argument("--max_llm_calls", type=int, default=MAX_LLM_CALLS_PER_RUN, help="Safety cap on live LLM API calls per run.")
    parser.add_argument("--resume_run", type=str, default=None, help="Resume an existing run from its durable LangGraph/JSON checkpoint.")
    parser.add_argument(
        "--from_stage",
        default="auto",
        choices=["auto", "animator", "render", "review"],
        help="Optional explicit entry stage when resuming.",
    )
    parser.add_argument(
        "--repair_scenes",
        type=str,
        default=None,
        help="Comma-separated 1-based scene indexes to regenerate on resume, e.g. 2,4.",
    )
    parser.add_argument(
        "--no_gemini_state",
        action="store_true",
        help="Disable server-side stateful Gemini Interactions API caching for this run.",
    )
    args = parser.parse_args()

    repair_scenes = (
        [int(x.strip()) for x in args.repair_scenes.split(",") if x.strip().isdigit()]
        if args.repair_scenes
        else None
    )
    artifacts = execute_full_pipeline(
        args.problem_number,
        language=args.lang,
        voice_provider=args.voice_provider,
        max_retries=args.max_retries,
        resume_run=args.resume_run,
        from_stage=args.from_stage,
        repair_scenes=repair_scenes,
        gemini_stateful_cache=not args.no_gemini_state,
        max_llm_calls=args.max_llm_calls,
    )
    print("\nPipeline complete:", flush=True)
    for key, value in artifacts.items():
        print(f" - {key}: {value}", flush=True)


if __name__ == "__main__":
    main()
