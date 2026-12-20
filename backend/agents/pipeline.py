import json
from datetime import datetime
from pathlib import Path
from langchain_core.prompts import ChatPromptTemplate

from config import PROMPTS_DIR, OUTPUT_DIR
from schemas import (
    AnimationReviewOutput,
    ManimScriptOutput,
    SolverOutput,
    StoryboardOutput,
    TeachingScriptOutput,
    TestCaseOutput,
)
from agents.llm_factory import get_llm
from tools.leetcode_source import fetch_problem
from tools.tts_engine import synthesize_scene_audio
from tools.manim_runner import check_syntax, render_manim_video
from tools.code_validator import run_validation_program


def _load_prompt(filename: str) -> str:
    return (PROMPTS_DIR / filename).read_text(encoding="utf-8")


def run_solver_agent(
    problem_data: dict, language: str, validation_feedback: str = ""
) -> SolverOutput:
    llm = get_llm(temperature=0.1).with_structured_output(SolverOutput)
    prompt = ChatPromptTemplate.from_messages([
        ("system", _load_prompt("solver.md")),
        ("human", (
            "Target Programming Language: {language}\n\n"
            "Fetched LeetCode Problem Payload:\n{problem_json}"
            "\n\nValidation feedback to address, if any:\n{validation_feedback}"
        )),
    ])
    chain = prompt | llm
    return chain.invoke({
        "language": language,
        "problem_json": json.dumps(problem_data, indent=2),
        "validation_feedback": validation_feedback,
    })


def run_test_case_agent(
    problem_data: dict,
    solver_output: SolverOutput,
    language: str,
    validation_feedback: str = "",
) -> TestCaseOutput:
    llm = get_llm(temperature=0.1).with_structured_output(TestCaseOutput)
    prompt = ChatPromptTemplate.from_messages([
        ("system", _load_prompt("test_cases.md")),
        ("human", (
            "Target Programming Language: {language}\n\n"
            "Fetched LeetCode Problem Payload:\n{problem_json}\n\n"
            "SolverOutput:\n{solver_json}\n\n"
            "Previous validation feedback, if any:\n{validation_feedback}"
        )),
    ])
    chain = prompt | llm
    return chain.invoke({
        "language": language,
        "problem_json": json.dumps(problem_data, indent=2),
        "solver_json": solver_output.model_dump_json(indent=2),
        "validation_feedback": validation_feedback,
    })


def run_teaching_script_agent(
    problem_data: dict,
    solver_output: SolverOutput,
    test_cases: TestCaseOutput,
) -> TeachingScriptOutput:
    llm = get_llm(temperature=0.2).with_structured_output(TeachingScriptOutput)
    prompt = ChatPromptTemplate.from_messages([
        ("system", _load_prompt("teaching.md")),
        ("human", (
            "Problem data:\n{problem_json}\n\n"
            "Validated solver analysis:\n{solver_json}\n\n"
            "Validated test cases:\n{test_cases_json}"
        )),
    ])
    chain = prompt | llm
    return chain.invoke({
        "problem_json": json.dumps(problem_data, indent=2),
        "solver_json": solver_output.model_dump_json(indent=2),
        "test_cases_json": json.dumps(
            [case.model_dump(mode="json") for case in test_cases.test_cases],
            indent=2,
        ),
    })


def run_storyboard_agent(
    solver_output: SolverOutput,
    teaching_script: str,
    test_cases: TestCaseOutput,
) -> StoryboardOutput:
    llm = get_llm(temperature=0.3).with_structured_output(StoryboardOutput)
    prompt = ChatPromptTemplate.from_messages([
        ("system", _load_prompt("storyboard.md")),
        ("human", (
            "Solver Analysis Output:\n{solver_json}\n\n"
            "Teaching Script:\n{teaching_script}\n\n"
            "Validated Test Cases:\n{test_cases_json}"
        )),
    ])
    chain = prompt | llm
    return chain.invoke({
        "solver_json": solver_output.model_dump_json(indent=2),
        "teaching_script": teaching_script,
        "test_cases_json": json.dumps(
            [case.model_dump(mode="json") for case in test_cases.test_cases],
            indent=2,
        ),
    })


def run_animator_agent(
    storyboard: StoryboardOutput,
    audio_manifest: list[dict],
    error_feedback: str = "",
    previous_code: str = "",
) -> str:
    llm = get_llm(temperature=0.1).with_structured_output(ManimScriptOutput)

    human_msg = (
        "Storyboard JSON:\n{storyboard_json}\n\n"
        "Audio Manifest (Exact File Paths & Durations):\n{audio_json}"
    )
    if error_feedback:
        human_msg += (
            "\n\nPREVIOUS ATTEMPT FAILED WITH ERROR:\n{error_feedback}\n\n"
            "Previous Code:\n{previous_code}\n\n"
            "Fix the error and return complete, valid Manim Python code."
        )

    prompt = ChatPromptTemplate.from_messages([
        ("system", _load_prompt("animator.md")),
        ("human", human_msg),
    ])
    chain = prompt | llm
    result: ManimScriptOutput = chain.invoke({
        "storyboard_json": storyboard.model_dump_json(indent=2),
        "audio_json": json.dumps(audio_manifest, indent=2),
        "error_feedback": error_feedback,
        "previous_code": previous_code,
    })
    return result.python_code


def run_review_agent(
    storyboard: StoryboardOutput,
    audio_manifest: list[dict],
    manim_code: str,
    render_log: str,
) -> AnimationReviewOutput:
    llm = get_llm(temperature=0.0).with_structured_output(AnimationReviewOutput)
    prompt = ChatPromptTemplate.from_messages([
        ("system", _load_prompt("review.md")),
        ("human", (
            "Storyboard:\n{storyboard_json}\n\n"
            "Audio manifest:\n{audio_json}\n\n"
            "Manim source:\n{manim_code}\n\n"
            "Render log:\n{render_log}"
        )),
    ])
    chain = prompt | llm
    return chain.invoke({
        "storyboard_json": storyboard.model_dump_json(indent=2),
        "audio_json": json.dumps(audio_manifest, indent=2),
        "manim_code": manim_code,
        "render_log": render_log[-6000:],
    })


def save_solver_markdown_report(solver: SolverOutput, out_path: Path) -> None:
    lines = [
        f"# LeetCode {solver.problem_number}: {solver.problem_title} ({solver.language})",
        "",
        "## 1. What is the Question?",
        solver.question_explanation,
        "",
        "## 2. Basic Intuition",
        solver.basic_intuition,
        "",
        "## 3. Solutions, Complexities & Dry Runs",
    ]
    for idx, app in enumerate(solver.approaches, 1):
        lines.extend([
            f"### {idx}. [{app.approach_tier}] {app.approach_name}",
            "",
            "**Intuition & Logic:**",
            app.intuition_and_logic,
            "",
            f"**Code ({solver.language}):**",
            f"```{solver.language.lower()}",
            app.code,
            "```",
            "",
            "**Code Walkthrough:**",
            app.code_walkthrough,
            "",
            f"**Time Complexity:** `{app.time_complexity}`",
            f"- *Derivation:* {app.time_complexity_explanation}",
            "",
            f"**Space Complexity:** `{app.space_complexity}`",
            f"- *Derivation:* {app.space_complexity_explanation}",
            "",
            "#### Execution Traces & Dry Runs",
        ])
        for dr in app.dry_runs:
            lines.extend([
                f"- **{dr.example_label}** | Input: `{dr.input_data}` | Expected: `{dr.expected_output}`",
            ])
            for step in dr.steps:
                lines.append(f"  - Step {step.step_number}: {step.action_taken} -> `{step.state_description}`")
            lines.append(f"  - **Verified Output:** `{dr.final_result_verified}`")
        lines.append("")

    out_path.write_text("\n".join(lines), encoding="utf-8")


def _validate_test_case_output(
    test_output: TestCaseOutput,
    solver_output: SolverOutput,
    problem_data: dict,
) -> None:
    if not solver_output.approaches:
        raise ValueError("The solver returned no solution approaches to validate.")
    if not test_output.test_cases:
        raise ValueError("The test-case agent returned no test cases.")
    expected_indexes = set(range(1, len(solver_output.approaches) + 1))
    actual_indexes = [program.approach_index for program in test_output.validation_programs]
    if len(actual_indexes) != len(set(actual_indexes)) or set(actual_indexes) != expected_indexes:
        raise ValueError(
            "The test-case agent must return exactly one validation program "
            "for every solver approach."
        )
    for program in test_output.validation_programs:
        approach_code = "".join(
            solver_output.approaches[program.approach_index - 1].code.split()
        )
        program_code = "".join(program.source_code.split())
        if not approach_code or approach_code not in program_code:
            raise ValueError(
                f"Validation program {program.approach_index} must include the "
                "matching solution code verbatim."
            )
    _validate_source_examples(test_output, problem_data.get("examples", []))


def _validate_source_examples(
    test_output: TestCaseOutput, examples: list[dict]
) -> None:
    source_cases = [
        case
        for case in test_output.test_cases
        if case.source_example_number is not None
    ]
    expected_numbers = set(range(1, len(examples) + 1))
    actual_numbers = [case.source_example_number for case in source_cases]
    if len(actual_numbers) != len(set(actual_numbers)) or set(actual_numbers) != expected_numbers:
        raise ValueError(
            "The test-case agent must include every fetched LeetCode example "
            "exactly once and must not invent source example numbers."
        )

    for case in source_cases:
        example_number = case.source_example_number
        if example_number is None:
            continue
        try:
            source_output = json.loads(examples[example_number - 1]["output"])
        except (IndexError, KeyError, TypeError, json.JSONDecodeError) as exc:
            raise ValueError(
                f"Fetched LeetCode example {example_number} has an output "
                "that cannot be validated as JSON."
            ) from exc
        expected_json = json.dumps(
            case.expected_output, sort_keys=True, separators=(",", ":")
        )
        source_json = json.dumps(
            source_output, sort_keys=True, separators=(",", ":")
        )
        if expected_json != source_json:
            raise ValueError(
                f"Test case {case.case_name!r} does not preserve the fetched "
                f"output for LeetCode example {example_number}."
            )


def _format_validation_feedback(results: list[dict]) -> str:
    failures = [
        result
        for result in results
        if result["result"]["status"] == "failed"
    ]
    return json.dumps(failures, indent=2)


def execute_full_pipeline(
    problem_number: int,
    language: str = "python",
    max_retries: int = 3,
    quality: str = "qh",
    validation_timeout: float = 10.0,
) -> dict:
    if max_retries < 1:
        raise ValueError("max_retries must be at least 1.")
    if validation_timeout <= 0:
        raise ValueError("validation_timeout must be greater than 0.")

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    run_dir = OUTPUT_DIR / f"lc_{problem_number}_{timestamp}"
    run_dir.mkdir(parents=True, exist_ok=True)

    print(f"Run directory created at: {run_dir}")

    print(f"[1/6] Fetching LeetCode #{problem_number} ({language}) via leetcode_source...")
    problem_data = fetch_problem(problem_number, language=language, save_dir=run_dir)
    (run_dir / "problem_data.json").write_text(json.dumps(problem_data, indent=2), encoding="utf-8")

    print("[2/6] Solving and validating every generated approach...")
    solver_output: SolverOutput | None = None
    test_output: TestCaseOutput | None = None
    validation_results: list[dict] = []
    validation_feedback = ""
    for attempt in range(1, max_retries + 1):
        solver_output = run_solver_agent(
            problem_data,
            language=language,
            validation_feedback=validation_feedback,
        )
        (run_dir / f"solver_analysis_attempt_{attempt}.json").write_text(
            solver_output.model_dump_json(indent=2), encoding="utf-8"
        )
        test_output = run_test_case_agent(
            problem_data,
            solver_output,
            language,
            validation_feedback=validation_feedback,
        )
        (run_dir / f"test_cases_attempt_{attempt}.json").write_text(
            test_output.model_dump_json(indent=2), encoding="utf-8"
        )
        try:
            _validate_test_case_output(
                test_output, solver_output, problem_data
            )
        except ValueError as exc:
            validation_feedback = str(exc)
            attempt_validation_path = run_dir / f"test_validation_attempt_{attempt}.json"
            attempt_validation_path.write_text(
                json.dumps(
                    {"status": "failed", "reason": validation_feedback},
                    indent=2,
                ),
                encoding="utf-8",
            )
            if attempt == max_retries:
                raise RuntimeError(
                    "Test-case generation failed its contract after "
                    f"{max_retries} attempts. See "
                    f"{attempt_validation_path}."
                ) from exc
            continue
        validation_results = []
        programs = {
            program.approach_index: program
            for program in test_output.validation_programs
        }
        expected_outputs = [
            case.expected_output for case in test_output.test_cases
        ]
        for approach_index, program in sorted(programs.items()):
            result = run_validation_program(
                language,
                program.source_code,
                expected_outputs,
                timeout_seconds=validation_timeout,
            )
            validation_results.append({
                "approach_index": approach_index,
                "approach_name": solver_output.approaches[approach_index - 1].approach_name,
                "result": result,
            })
        (run_dir / f"test_validation_attempt_{attempt}.json").write_text(
            json.dumps(validation_results, indent=2), encoding="utf-8"
        )
        if all(result["result"]["status"] != "failed" for result in validation_results):
            break
        validation_feedback = _format_validation_feedback(validation_results)

    if solver_output is None or test_output is None:
        raise RuntimeError("The solver and test-case validation stages did not run.")
    if any(result["result"]["status"] == "failed" for result in validation_results):
        last_validation_path = run_dir / f"test_validation_attempt_{max_retries}.json"
        raise RuntimeError(
            f"Generated solutions did not pass local validation after {max_retries} "
            f"attempts. See {last_validation_path}."
        )

    (run_dir / "solver_analysis.json").write_text(solver_output.model_dump_json(indent=2), encoding="utf-8")
    save_solver_markdown_report(solver_output, run_dir / "solver_explanation.md")
    (run_dir / "test_cases.json").write_text(
        test_output.model_dump_json(indent=2), encoding="utf-8"
    )
    (run_dir / "test_validation.json").write_text(
        json.dumps(validation_results, indent=2), encoding="utf-8"
    )

    print("[3/6] Writing the teaching script and storyboard...")
    teaching = run_teaching_script_agent(problem_data, solver_output, test_output)
    (run_dir / "teaching_script.txt").write_text(teaching.script, encoding="utf-8")
    storyboard = run_storyboard_agent(solver_output, teaching.script, test_output)
    (run_dir / "storyboard.json").write_text(storyboard.model_dump_json(indent=2), encoding="utf-8")

    print("[4/6] Synthesizing TTS Voiceover Clips...")
    audio_manifest = synthesize_scene_audio(storyboard, run_dir / "audio")
    (run_dir / "audio_manifest.json").write_text(json.dumps(audio_manifest, indent=2), encoding="utf-8")

    print("[5/6] Generating, rendering, and reviewing the Manim video...")
    script_path = run_dir / "solution_video.py"
    error_feedback = ""
    code = ""
    review: AnimationReviewOutput | None = None
    render_log = ""

    for attempt in range(1, max_retries + 1):
        print(f"   -> Animator attempt {attempt}/{max_retries}...")
        code = run_animator_agent(storyboard, audio_manifest, error_feedback, code)
        script_path.write_text(code, encoding="utf-8")

        syntax_ok, syntax_err = check_syntax(script_path)
        if not syntax_ok:
            print("   -> Syntax error caught, feeding back to Animator...")
            error_feedback = f"SyntaxError:\n{syntax_err}"
            continue

        render_ok, render_log = render_manim_video(
            script_path, run_dir, quality=quality
        )
        if render_ok:
            print("   -> Render succeeded; reviewing source and audio timing...")
            review = run_review_agent(
                storyboard, audio_manifest, code, render_log
            )
            review_path = run_dir / f"animation_review_attempt_{attempt}.json"
            review_path.write_text(
                review.model_dump_json(indent=2), encoding="utf-8"
            )
            if (
                review.approved
                and review.animation_quality >= 7
                and review.audio_quality >= 7
                and review.sync_quality >= 7
            ):
                (run_dir / "animation_review.json").write_text(
                    review.model_dump_json(indent=2), encoding="utf-8"
                )
                print("   -> Review approved the rendered video.")
                break
            error_feedback = (
                "Source-and-audio review did not approve the render.\n"
                + review.model_dump_json(indent=2)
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

    print("[6/6] Pipeline complete.")
    return {
        "run_dir": str(run_dir),
        "solver_markdown": str(run_dir / "solver_explanation.md"),
        "test_cases": str(run_dir / "test_cases.json"),
        "test_validation": str(run_dir / "test_validation.json"),
        "teaching_script": str(run_dir / "teaching_script.txt"),
        "storyboard": str(run_dir / "storyboard.json"),
        "manim_script": str(script_path),
        "animation_review": str(run_dir / "animation_review.json"),
        "video_dir": str(run_dir / "videos"),
    }
