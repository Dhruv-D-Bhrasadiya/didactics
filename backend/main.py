import argparse
import json
from datetime import datetime
from pathlib import Path

from backend.configs import OUTPUT_DIR
from backend.services.leetcode_source import fetch_problem
from backend.agents.solver_agent import run_solver_agent
from backend.agents.teaching_agent import run_teaching_agent
from backend.agents.storyboard_agent import run_storyboard_agent
from backend.agents.animator_agent import run_animator_agent
from backend.agents.review_agent import run_review_agent
from backend.schemas.solver_schema import SolverOutput
from backend.schemas.teaching_schema import TeachingOutput
from backend.schemas.storyboard_schema import StoryboardOutput
from backend.services.tts import synthesize_scene_audio
from backend.services.manim_runner import check_syntax, render_manim_video
from backend.services.checkpoints import CheckpointStore
from backend.services.pipeline_orchestrator import PipelineOrchestrator
from backend.services.quality_checks import build_quality_report
from backend.services.llm_telemetry import set_run_directory


def _progress(run_id: str, message: str) -> None:
    stamp = datetime.now().strftime("%H:%M:%S")
    print(f"[{stamp}] [{run_id}] {message}", flush=True)


def execute_full_pipeline(
    problem_number: int | None,
    language: str = "python",
    voice_provider: str = "gtts",
    max_retries: int = 3,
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
    else:
        if problem_number is None:
            raise ValueError("problem_number is required unless --resume_run is supplied.")
        run_id = f"{datetime.now().strftime('%Y%m%d_%H%M%S')}_{problem_number:04d}_{language.lower()}"
        run_dir = (OUTPUT_DIR / run_id).resolve()

    audio_dir = run_dir / "audio"
    media_dir = run_dir / "media"
    for directory in (run_dir, run_dir / "agents", audio_dir, media_dir):
        directory.mkdir(parents=True, exist_ok=True)

    set_run_directory(run_dir)
    checkpoints = CheckpointStore(run_dir, run_id, problem_number, language)
    checkpoints.update_state(voice_provider=voice_provider)
    orchestrator = PipelineOrchestrator(checkpoints)
    script_path = run_dir / "solution_video.py"

    try:
        state = checkpoints.state()
        if state.get("status") == "completed":
            _progress(run_id, "Run is already completed; returning saved artifacts.")
            quality = checkpoints.load_json("quality_report") or {}
            return {
                "run_id": run_id, "run_dir": str(run_dir), "media_dir": str(media_dir),
                "manim_source": str(script_path), "review": str(run_dir / "agents" / "review.json"),
                "video": quality.get("video_check", {}).get("video_path"),
            }

        _progress(run_id, "Starting/resuming pipeline.")
        problem_artifact = checkpoints.load_json("problem")
        if problem_artifact is None:
            checkpoints.begin_stage("problem_fetch")
            _progress(run_id, f"Fetching LeetCode problem {problem_number}.")
            problem_data = fetch_problem(problem_number, language=language, save_dir=None)
            problem_artifact = {"problem": problem_data}
            checkpoints.save_json("problem", problem_artifact, "problem_fetched")
        else:
            problem_data = problem_artifact["problem"]
            checkpoints.save_json("problem", problem_artifact, "problem_restored", advance_checkpoint=False)
            _progress(run_id, "Problem source restored from the run checkpoint.")
        problem_text = problem_data if isinstance(problem_data, str) else json.dumps(
            problem_data, ensure_ascii=False, default=str
        )

        _progress(run_id, "Solver stage.")
        solver = orchestrator.run_model_stage("solver", SolverOutput, run_solver_agent, problem_text, language)
        _progress(run_id, "Teaching stage.")
        teaching = orchestrator.run_model_stage("teaching", TeachingOutput, run_teaching_agent, problem_text, solver)
        _progress(run_id, "Storyboard stage.")
        storyboard = orchestrator.run_model_stage("storyboard", StoryboardOutput, run_storyboard_agent, teaching, solver)

        _progress(run_id, "Audio stage: validating cached scene audio.")
        audio_manifest = checkpoints.load_json("audio_manifest")
        expected_indexes = {scene.scene_index for scene in storyboard.scenes}
        audio_by_index = {item["scene_index"]: item for item in (audio_manifest or [])}
        missing_audio = [
            index for index in expected_indexes
            if index not in audio_by_index or not Path(audio_by_index[index].get("audio_path", "")).exists()
        ]
        if audio_manifest is None or missing_audio:
            checkpoints.begin_stage("audio")
            count = len(expected_indexes) if audio_manifest is None else len(missing_audio)
            _progress(run_id, f"Generating audio for {count} scene(s); each completed scene is checkpointed.")
            audio_manifest = synthesize_scene_audio(
                storyboard, audio_dir / f"lc_{problem_number:04d}",
                provider=voice_provider, fallback_to_gtts=True,
                scene_indices=sorted(expected_indexes) if audio_manifest is None else sorted(missing_audio),
                existing_manifest=audio_manifest or [],
                checkpoint_callback=lambda value: checkpoints.save_json(
                    "audio_manifest", value, "audio_scene_completed", advance_checkpoint=False
                ),
            )
            checkpoints.save_json("audio_manifest", audio_manifest, "audio_synthesized")
        else:
            checkpoints.save_json("audio_manifest", audio_manifest, "audio_restored", advance_checkpoint=False)
            _progress(run_id, "All scene audio files restored; skipping TTS calls.")

        last_review = checkpoints.load_json("review")
        previous_code = checkpoints.load_text("animation_source") or ""
        state = checkpoints.state()
        error_feedback = ""
        if state.get("status") == "failed" and state.get("failed_stage") != "animator_repair":
            # A failed provider/agent/audio stage must resume from its own checkpoint,
            # not replay stale review findings from an earlier render.
            error_feedback = state.get("last_error", "")
        elif last_review and not last_review.get("approved", False):
            error_feedback = "Resume using the latest review findings: " + json.dumps(last_review, ensure_ascii=False)
        elif state.get("status") == "failed" and state.get("last_error"):
            error_feedback = state["last_error"]

        _progress(run_id, "Animator stage: restoring completed methods and generating only missing/flagged scenes.")
        code = run_animator_agent(
            storyboard, audio_manifest, error_feedback, previous_code, checkpoint_store=checkpoints
        )
        script_path.write_text(code, encoding="utf-8")
        checkpoints.save_text("animation_source", code, "animation_source_saved")

        last_quality = checkpoints.load_json("quality_report") or {}
        last_render_log = checkpoints.load_text("render_log") or ""
        source_is_same = bool(previous_code and previous_code == code)
        cached_video = last_quality.get("video_check", {}).get("video_path")
        cached_render_ok = (
            source_is_same and cached_video and Path(cached_video).exists()
            and last_quality.get("render_passed", False)
        )

        for attempt in range(1, max_retries + 1):
            state = checkpoints.state()
            total_attempt = int(state.get("review_attempts", 0)) + 1
            checkpoints.begin_stage("syntax_and_render")
            _progress(run_id, f"Preflight/render attempt {total_attempt}.")
            syntax_ok, syntax_error = check_syntax(script_path)
            if not syntax_ok:
                render_ok, render_log = False, f"Python syntax check failed:\n{syntax_error}"
                _progress(run_id, "Syntax preflight failed; Review Agent will still be called with source and diagnostics.")
            elif cached_render_ok and attempt == 1:
                render_ok, render_log = True, last_render_log
                _progress(run_id, "Reusing the successful render from the previous attempt.")
            else:
                _progress(run_id, f"Rendering into {media_dir}.")
                render_ok, render_log = render_manim_video(script_path, media_dir)
                _progress(run_id, "Manim render completed." if render_ok else "Manim render failed.")

            quality_report = build_quality_report(
                code, script_path, media_dir, audio_manifest,
                len(storyboard.scenes), syntax_ok, render_ok,
            )
            checkpoints.save_json("quality_report", quality_report, f"quality_attempt_{total_attempt}")
            checkpoints.save_text("render_log", render_log, f"render_log_attempt_{total_attempt}")

            _progress(run_id, "Calling the existing Review Agent (even if syntax/render checks failed).")
            checkpoints.begin_stage("review")
            review = run_review_agent(storyboard, audio_manifest, code, render_log, quality_report)
            checkpoints.save_json("review", review.model_dump(mode="json"), "review_completed")
            checkpoints.update_state(review_attempts=total_attempt)

            if review.approved and quality_report.get("required_checks_passed"):
                _progress(run_id, "Review approved and all deterministic quality gates passed.")
                checkpoints.mark_completed()
                return {
                    "run_id": run_id, "run_dir": str(run_dir), "media_dir": str(media_dir),
                    "manim_source": str(script_path),
                    "review": str(run_dir / "agents" / "review.json"),
                    "video": quality_report.get("video_check", {}).get("video_path"),
                    "quality_report": quality_report,
                }

            error_feedback = (
                "Review rejected this render. Repair only affected scene(s) where evidence identifies them. "
                + review.model_dump_json()
            )
            checkpoints.update_state(status="running", current_stage="animator_repair",
                                      last_error=error_feedback[-4000:])
            _progress(run_id, "Review did not approve the render; findings saved in agents/review.json.")
            if attempt == max_retries:
                break
            _progress(run_id, "Preparing targeted scene repair from review evidence.")
            code = run_animator_agent(
                storyboard, audio_manifest, error_feedback, code, checkpoint_store=checkpoints
            )
            script_path.write_text(code, encoding="utf-8")
            checkpoints.save_text("animation_source", code, "animation_source_saved")
            previous_code = code
            cached_render_ok = False

        raise RuntimeError(
            f"Rendering/review did not pass after {max_retries} attempt(s). "
            f"Last review: {json.dumps(checkpoints.load_json('review'), ensure_ascii=False)}"
        )
    except Exception as exc:
        current = checkpoints.state().get("current_stage", "unknown")
        checkpoints.mark_failed(str(exc), stage=current)
        _progress(run_id, f"FAILED in stage '{current}': {exc}")
        raise


def main():
    parser = argparse.ArgumentParser(description="Generate a LeetCode teaching video with resumable checkpoints.")
    parser.add_argument("--problem_number", type=int, help="LeetCode problem number.")
    parser.add_argument("--lang", default="python", choices=["python", "java", "c", "c++", "javascript"])
    parser.add_argument("--voice_provider", default="gtts", choices=["gtts", "elevenlabs"])
    parser.add_argument("--max_retries", type=int, default=3)
    parser.add_argument("--resume_run", type=str, default=None, help="Resume an existing run from its last durable checkpoint.")
    args = parser.parse_args()
    artifacts = execute_full_pipeline(
        args.problem_number, language=args.lang, voice_provider=args.voice_provider,
        max_retries=args.max_retries, resume_run=args.resume_run,
    )
    print("\nPipeline complete:", flush=True)
    for key, value in artifacts.items():
        print(f" - {key}: {value}", flush=True)


if __name__ == "__main__":
    main()
