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
from backend.services.save_agent_output import save_any_schema_md
from backend.services.tts import synthesize_scene_audio
from backend.services.manim_runner import check_syntax, render_manim_video
from backend.services.checkpoints import CheckpointStore
from backend.services.pipeline_orchestrator import PipelineOrchestrator
from backend.services.quality_checks import build_quality_report


def execute_full_pipeline(problem_number: int | None, language: str = "python",
                          voice_provider: str = "gtts", max_retries: int = 3,
                          resume_run: str | None = None) -> dict:
    if resume_run:
        run_id = resume_run
        run_dir = OUTPUT_DIR / run_id
        if not (run_dir / "run_state.json").exists():
            raise FileNotFoundError(f"No resumable run state found for {run_dir}.")
        state = json.loads((run_dir / "run_state.json").read_text(encoding="utf-8"))
        problem_number = problem_number or int(state["problem_number"])
        language = state.get("language", language)
    else:
        if problem_number is None:
            raise ValueError("problem_number is required unless --resume_run is supplied.")
        run_id = f"{datetime.now().strftime('%Y%m%d_%H%M%S')}_{problem_number:04d}_{language.lower()}"
        run_dir = OUTPUT_DIR / run_id

    agent_dir, audio_dir, video_dir = run_dir / "agent_outputs", run_dir / "audio", run_dir / "video"
    for directory in (run_dir, agent_dir, audio_dir, video_dir):
        directory.mkdir(parents=True, exist_ok=True)

    checkpoints = CheckpointStore(run_dir, run_id, problem_number, language)
    orchestrator = PipelineOrchestrator(checkpoints)
    script_path = run_dir / "solution_video.py"
    try:
        cached_problem = checkpoints.load_json("problem")
        if cached_problem is None:
            problem_data = fetch_problem(problem_number, language=language, save_dir=run_dir)
            checkpoints.save_json("problem", {"problem": problem_data}, "problem_fetched")
        else:
            problem_data = cached_problem["problem"]
        problem_text = problem_data if isinstance(problem_data, str) else json.dumps(problem_data, ensure_ascii=False, default=str)

        solver = orchestrator.run_model_stage("solver", SolverOutput, run_solver_agent, problem_text, language)
        save_any_schema_md(payload=solver, out_dir=agent_dir / "solver")
        teaching = orchestrator.run_model_stage("teaching", TeachingOutput, run_teaching_agent, problem_text, solver)
        save_any_schema_md(payload=teaching, out_dir=agent_dir / "teaching")
        storyboard = orchestrator.run_model_stage("storyboard", StoryboardOutput, run_storyboard_agent, teaching, solver)
        save_any_schema_md(payload=storyboard, out_dir=agent_dir / "storyboard")

        audio_cached = checkpoints.load_json("audio_manifest")
        if audio_cached is None:
            audio_manifest = synthesize_scene_audio(storyboard, audio_dir / f"lc_{problem_number:04d}",
                                                    provider=voice_provider, fallback_to_gtts=True)
        else:
            audio_manifest = audio_cached
            missing = [item["scene_index"] for item in audio_manifest if not Path(item.get("audio_path", "")).exists()]
            present = {item["scene_index"] for item in audio_manifest}
            missing.extend(scene.scene_index for scene in storyboard.scenes if scene.scene_index not in present)
            if missing:
                audio_manifest = synthesize_scene_audio(storyboard, audio_dir / f"lc_{problem_number:04d}",
                    provider=voice_provider, fallback_to_gtts=True, scene_indices=sorted(set(missing)),
                    existing_manifest=audio_manifest)
        checkpoints.save_json("audio_manifest", audio_manifest, "audio_synthesized")

        previous_code = checkpoints.load_text("animation_source") or ""
        error_feedback, last_review, render_log, quality_report = "", None, "", {}
        for attempt in range(1, max_retries + 1):
            code = run_animator_agent(storyboard, audio_manifest, error_feedback, previous_code)
            script_path.write_text(code, encoding="utf-8")
            checkpoints.save_text("animation_source", code, "animation_generated")
            syntax_ok, syntax_error = check_syntax(script_path)
            if not syntax_ok:
                error_feedback = f"SyntaxError in generated source: {syntax_error}"
                previous_code = code
                continue
            render_ok, render_log = render_manim_video(script_path, video_dir)
            if not render_ok:
                error_feedback = f"Manim render failed: {render_log[-5000:]}"
                previous_code = code
                continue

            quality_report = build_quality_report(code, script_path, video_dir, audio_manifest,
                len(storyboard.scenes), syntax_ok, render_ok)
            last_review = run_review_agent(storyboard, audio_manifest, code, render_log, quality_report)
            review_path = agent_dir / f"animation_review_attempt_{attempt}.json"
            review_path.parent.mkdir(parents=True, exist_ok=True)
            review_path.write_text(last_review.model_dump_json(indent=2), encoding="utf-8")
            checkpoints.save_json("latest_review", last_review.model_dump(mode="json"), "review_completed")
            if last_review.approved and quality_report.get("required_checks_passed"):
                checkpoints.save_json("approved_review", last_review.model_dump(mode="json"), "approved")
                (agent_dir / "approved_review.json").write_text(last_review.model_dump_json(indent=2), encoding="utf-8")
                break
            error_feedback = "Review requested a targeted repair. Findings: " + last_review.model_dump_json()
            previous_code = code

        if last_review is None or not last_review.approved or not quality_report.get("required_checks_passed"):
            raise RuntimeError(f"Rendering/review did not pass after {max_retries} attempts. Last feedback: {error_feedback}")
        checkpoints.mark_completed()
        return {"run_id": run_id, "run_dir": str(run_dir), "video_dir": str(video_dir),
                "manim_source": str(script_path), "review": str(agent_dir / "approved_review.json"),
                "quality_report": quality_report}
    except Exception as exc:
        checkpoints.mark_failed(str(exc))
        raise


def main():
    parser = argparse.ArgumentParser(description="Generate a LeetCode teaching video with resumable checkpoints.")
    parser.add_argument("--problem_number", type=int, help="LeetCode problem number.")
    parser.add_argument("--lang", default="python", choices=["python", "java", "c", "c++", "javascript"])
    parser.add_argument("--voice_provider", default="gtts", choices=["gtts", "elevenlabs"])
    parser.add_argument("--max_retries", type=int, default=3)
    parser.add_argument("--resume_run", type=str, default=None, help="Resume an existing failed run by output folder name.")
    args = parser.parse_args()
    artifacts = execute_full_pipeline(args.problem_number, language=args.lang, voice_provider=args.voice_provider,
                                      max_retries=args.max_retries, resume_run=args.resume_run)
    print("\nPipeline complete:")
    for key, value in artifacts.items():
        print(f" - {key}: {value}")


if __name__ == "__main__":
    main()
