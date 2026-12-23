import json
import argparse
from datetime import datetime

from backend.configs import OUTPUT_DIR
from backend.services.leetcode_source import fetch_problem
from backend.agents.solver_agent import run_solver_agent
from backend.agents.teaching_agent import run_teaching_agent
from backend.agents.storyboard_agent import run_storyboard_agent
from backend.agents.animator_agent import run_animator_agent
from backend.agents.review_agent import run_review_agent
from backend.services.save_agent_output import save_any_schema_md
from backend.services.tts import synthesize_scene_audio
from backend.services.manim_runner import check_syntax, render_manim_video


def execute_full_pipeline(problem_number: int, language: str = "python", voice_provider: str = "gtts", max_retries: int = 3) -> dict:
    run_dir = OUTPUT_DIR / f"{datetime.now().strftime('%Y%m%d_%H%M%S')}_{problem_number:04d}_{language.lower()}"
    AGENT_OUPUT_DIR = run_dir / "agent_outputs"
    AUDIO_DIR = run_dir / "audio"
    VIDEO_DIR = run_dir / "video"
    for dir in [run_dir, AGENT_OUPUT_DIR, AUDIO_DIR, VIDEO_DIR]:
        dir.mkdir(parents=True, exist_ok=True)

    print(f"[1/7] Fetching LeetCode #{problem_number} ({language}) via leetcode_source...")

    problem_data = fetch_problem(problem_number, language=language, save_dir=run_dir)

    print("[2/7] Running Solver Agent (Brute Force -> Optimizations -> Complexities -> Dry Runs)...")
    solver_output = run_solver_agent(problem_data, language=language)
    save_any_schema_md(payload = solver_output, out_dir = AGENT_OUPUT_DIR / "solver_explanation.md")

    print(f"[3/7] Running Teaching Agent")
    teaching_ouput = run_teaching_agent(problem_data, solver_output)
    save_any_schema_md(payload = teaching_ouput, out_dir = AGENT_OUPUT_DIR / "teaching_explanation.md")

    print("[4/7] Running Storyboard & Narration Agent...")
    storyboard = run_storyboard_agent(teaching_ouput, solver_output)
    save_any_schema_md(payload = storyboard, out_dir = AGENT_OUPUT_DIR / "storyboard.md")

    print("[5/7] Synthesizing TTS Voiceover Clips...")
    audio_manifest = synthesize_scene_audio(storyboard, AUDIO_DIR / f"lc_{problem_number:04d}", provider=voice_provider)
    (AUDIO_DIR / "audio_manifest.json").write_text(json.dumps(audio_manifest, indent=2), encoding="utf-8")

    script_path = run_dir / "solution_video.py"
    error_feedback = ""
    code = ""

    for attempt in range(1, max_retries + 1):
        print("[6/7] Generating & Rendering Manim Video (with self-healing retries)...")
        print(f"   -> Animator attempt {attempt}/{max_retries}...")
        code = run_animator_agent(storyboard, audio_manifest, error_feedback, code)
        script_path.write_text(code, encoding="utf-8")

        syntax_ok, syntax_err = check_syntax(script_path)
        if not syntax_ok:
            print("   -> Syntax error caught, feeding back to Animator...")
            error_feedback = f"SyntaxError:\n{syntax_err}"
            continue

        render_ok, render_log = render_manim_video(script_path, VIDEO_DIR)

        if render_ok:
            print("   -> Video rendered successfully!")
            
            print(f"[7/7] Running Review Agent")
            review = run_review_agent(storyboard, audio_manifest, code, render_log)

            review_path = AGENT_OUPUT_DIR / f"animation_review_attempt_{attempt}.json"
            review_path.write_text(review.model_dump_json(indent=2), encoding="utf-8")

            if (
                review.approved
                and review.animation_quality >= 7
                and review.audio_quality >= 7
                and review.sync_quality >= 7
                ):
                (AGENT_OUPUT_DIR / "animation_review.json").write_text(review.model_dump_json(indent=2), encoding="utf-8")
                print("   -> Review approved the rendered video.")
                break

            error_feedback = (
                "Source-and-audio review did not approve the render.\n" + review.model_dump_json(indent=2)
            )

            continue    

        print("   -> Manim render error caught, feeding back to Animator...")
        error_feedback = render_log[-3000:]
    if review is None or not (
        review.approved
        and review.animation_quality >= 7
        and review.audio_quality >= 7
        and review.sync_quality >= 7
        ):
        raise RuntimeError(
            f"Manim rendering/review failed after {max_retries} attempts. "
            f"Last feedback:\n{error_feedback}"
            )


def main():
    parser = argparse.ArgumentParser(
        description="Generate a full LeetCode explanation & Manim video using LangChain + Gemini."
    )
    parser.add_argument("--problem_number", type=int, help="LeetCode problem number (e.g., 142)")
    parser.add_argument(
        "--lang",
        type=str,
        default="python",
        choices=["python", "java", "c", "c++", "javascript"],
        help="Target programming language for solutions (default: python)",
    )
    parser.add_argument("--voice_provider", type=str, default="gtts", choices=["gtts", "elevenlabs"], help="Voice provider for TTS (default: gtts)")
    parser.add_argument("--max_retries", type=int, default=3, help="Maximum retries for Manim rendering (default: 3)")  

    args = parser.parse_args()


    artifacts = execute_full_pipeline(args.problem_number, language=args.lang, voice_provider=args.voice_provider, max_retries=args.max_retries)
    print("\nPipeline Complete! Generated Artifacts:")
    
    for k, v in artifacts.items():
        print(f" - {k}: {v}")


if __name__ == "__main__":
    main()
