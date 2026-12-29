"""Durable LangGraph orchestration for the 5-agent Didactics pipeline.

Uses SqliteSaver persisted inside `output/<run_id>/langgraph_state.sqlite` so
`--resume_run` survives crashes, 429 quota stops, and partial animator/review cycles.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any, Literal, TypedDict

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph

from backend.agents.animator_agent import run_animator_agent
from backend.agents.review_agent import extract_flagged_scenes, run_review_agent
from backend.agents.solver_agent import run_solver_agent
from backend.agents.storyboard_agent import run_storyboard_agent
from backend.agents.teaching_agent import run_teaching_agent
from backend.schemas.review_schema import AnimationReviewOutput
from backend.schemas.solver_schema import SolverOutput
from backend.schemas.storyboard_schema import StoryboardOutput
from backend.schemas.teaching_schema import TeachingOutput
from backend.services.checkpoints import CheckpointStore, sha256_text
from backend.services.leetcode_source import fetch_problem
from backend.services.manim_runner import check_syntax, extract_failing_scene, render_manim_video
from backend.services.quality_checks import build_quality_report
from backend.services.tts import synthesize_scene_audio


class DidacticsState(TypedDict, total=False):
    run_id: str
    run_dir: str
    problem_number: int
    language: str
    voice_provider: str
    from_stage: str
    max_retries: int
    retry_budget_end: int

    problem_data: dict[str, Any]
    problem_text: str
    solver: dict[str, Any]
    teaching: dict[str, Any]
    storyboard: dict[str, Any]
    audio_manifest: list[dict[str, Any]]

    animation_source: str
    source_hash: str
    render_source_hash: str
    syntax_ok: bool
    render_ok: bool
    render_log: str
    quality_report: dict[str, Any]
    review: dict[str, Any]

    review_attempts: int
    target_scenes: list[int]
    error_feedback: str
    repair_needed: bool
    status: str
    video_path: str | None
    error: str


def _progress(run_id: str, message: str) -> None:
    stamp = datetime.now().strftime("%H:%M:%S")
    print(f"[{stamp}] [{run_id}] {message}", flush=True)


def _audio_ready(audio_manifest: list[dict] | None, storyboard: dict | None) -> bool:
    if not audio_manifest or not storyboard:
        return False
    expected = {int(s["scene_index"]) for s in storyboard.get("scenes") or []}
    if not expected:
        return False
    by_idx = {int(item["scene_index"]): item for item in audio_manifest}
    return all(
        idx in by_idx and Path(by_idx[idx].get("audio_path", "")).exists()
        for idx in expected
    )


def _render_cache_valid(checkpoints: CheckpointStore, source_code: str) -> tuple[bool, dict, str]:
    """Return (can_reuse, quality_report, render_log) when video matches exact source hash."""
    if not source_code:
        return False, {}, ""
    state = checkpoints.state()
    last_quality = checkpoints.load_json("quality_report") or {}
    last_log = checkpoints.load_text("render_log") or ""
    saved_code_hash = state.get("render_source_hash", "")
    current_hash = sha256_text(source_code)
    video_path = (last_quality.get("video_check") or {}).get("video_path")
    if (
        saved_code_hash
        and saved_code_hash == current_hash
        and video_path
        and Path(video_path).exists()
        and last_quality.get("render_passed", False)
    ):
        return True, last_quality, last_log
    return False, last_quality, last_log


def hydrate_resume_state(
    checkpoints: CheckpointStore,
    *,
    problem_number: int,
    language: str,
    voice_provider: str,
    max_retries: int,
    from_stage: str = "auto",
    repair_scenes: list[int] | None = None,
) -> DidacticsState:
    """Hydrate complete state from CheckpointStore for fresh, resumed, or legacy runs."""
    saved_state = checkpoints.state()
    problem_artifact = checkpoints.load_json("problem")
    problem_data = problem_artifact["problem"] if isinstance(problem_artifact, dict) and "problem" in problem_artifact else None
    problem_text = ""
    if problem_data is not None:
        problem_text = problem_data if isinstance(problem_data, str) else json.dumps(
            problem_data, ensure_ascii=False, default=str
        )

    solver = checkpoints.load_json("solver")
    teaching = checkpoints.load_json("teaching")
    storyboard = checkpoints.load_json("storyboard")
    audio_manifest = checkpoints.load_json("audio_manifest")
    animation_source = checkpoints.load_text("animation_source") or ""
    quality_report = checkpoints.load_json("quality_report") or {}
    render_log = checkpoints.load_text("render_log") or ""
    last_review = checkpoints.load_json("review")

    attempts = int(saved_state.get("review_attempts", 0))
    # Allow max_retries attempts on THIS execution (fresh or resumed) instead of deadlocking at cap!
    retry_budget_end = attempts + max(1, int(max_retries))

    error_feedback = ""
    target_scenes = sorted(set(int(i) for i in (repair_scenes or [])))

    if target_scenes:
        error_feedback = f"Explicit repair requested for scene(s): {target_scenes}."
    elif last_review and not last_review.get("approved", False):
        try:
            parsed_review = AnimationReviewOutput.model_validate(last_review)
            flagged = extract_flagged_scenes(parsed_review)
            if flagged:
                target_scenes = flagged
        except Exception:
            pass
        if not target_scenes and saved_state.get("flagged_scenes"):
            target_scenes = sorted(int(i) for i in saved_state["flagged_scenes"])
        error_feedback = (
            "Resume using latest review findings; repair ONLY affected scene(s): "
            + json.dumps(last_review, ensure_ascii=False)
        )
    elif saved_state.get("status") == "failed" and saved_state.get("last_error"):
        failed_stage = str(saved_state.get("failed_stage", ""))
        if failed_stage in {"animator", "animator_repair", "syntax_and_render", "review"} or failed_stage.startswith("animator_scene_"):
            error_feedback = str(saved_state.get("last_error", ""))
            if not target_scenes and saved_state.get("flagged_scenes"):
                target_scenes = sorted(int(i) for i in saved_state["flagged_scenes"])

    state: DidacticsState = {
        "run_id": checkpoints.run_id,
        "run_dir": str(checkpoints.run_dir),
        "problem_number": int(problem_number),
        "language": language,
        "voice_provider": voice_provider,
        "from_stage": from_stage,
        "max_retries": int(max_retries),
        "retry_budget_end": retry_budget_end,
        "review_attempts": attempts,
        "target_scenes": target_scenes,
        "error_feedback": error_feedback,
        "repair_needed": False,
        "status": "running",
        "source_hash": sha256_text(animation_source) if animation_source else "",
        "render_source_hash": saved_state.get("render_source_hash", ""),
        "animation_source": animation_source,
        "render_log": render_log,
        "quality_report": quality_report,
    }
    if problem_data is not None:
        state["problem_data"] = problem_data
        state["problem_text"] = problem_text
    if solver is not None:
        state["solver"] = solver
    if teaching is not None:
        state["teaching"] = teaching
    if storyboard is not None:
        state["storyboard"] = storyboard
    if audio_manifest is not None:
        state["audio_manifest"] = audio_manifest
    if last_review is not None:
        state["review"] = last_review
    return state


def determine_entry_node(state: DidacticsState, checkpoints: CheckpointStore) -> str:
    """Choose exact entry node cleanly so resumed runs never redo finished upstream stages."""
    requested = (state.get("from_stage") or "auto").strip().lower()
    has_storyboard = bool(state.get("storyboard"))
    has_audio = _audio_ready(state.get("audio_manifest"), state.get("storyboard"))
    code = state.get("animation_source") or ""
    target_scenes = state.get("target_scenes") or []

    if requested == "review" and has_storyboard and has_audio and code:
        return "syntax_and_render"
    if requested == "render" and has_storyboard and has_audio and code:
        return "syntax_and_render"
    if requested == "animator" and has_storyboard and has_audio:
        return "animator"

    # Auto mode: pick the earliest incomplete or explicitly invalidated stage.
    if not state.get("problem_data"):
        return "fetch_problem"
    if not state.get("solver"):
        return "solver"
    if not state.get("teaching"):
        return "teaching"
    if not has_storyboard:
        return "storyboard"
    if not has_audio:
        return "audio"

    saved_state = checkpoints.state()
    failed_stage = str(saved_state.get("failed_stage", ""))
    last_review = state.get("review") or {}
    render_valid, _, _ = _render_cache_valid(checkpoints, code)

    # If the run died during review right after a valid render (e.g. 429 on Gemini Vision!),
    # jump straight back to review without regenerating scenes OR re-rendering Manim!
    if (
        failed_stage == "review"
        and render_valid
        and not target_scenes
        and (not last_review or last_review.get("approved") is None)
    ):
        return "review"

    # If animator had a partial checkpoint or review flagged specific scenes, resume animator!
    if target_scenes or not code or failed_stage.startswith("animator") or failed_stage == "animator_repair":
        return "animator"

    # If code exists and passed render hash check, go straight to review if unapproved.
    if code and render_valid:
        if last_review and not last_review.get("approved", False):
            # Previous review already rejected this exact code with no localized scenes -> let animator retry
            return "animator"
        return "review"

    # If code exists on disk and animator completed all scenes, jump straight to syntax_and_render!
    saved_anim = checkpoints.load_json("animator") or {}
    expected_scenes = {int(s["scene_index"]) for s in (state.get("storyboard") or {}).get("scenes") or []}
    done_scenes = {int(i) for i in saved_anim.get("completed_scene_indexes") or []}
    if code and expected_scenes and expected_scenes.issubset(done_scenes):
        return "syntax_and_render"

    return "animator"


def build_didactics_graph(checkpoints: CheckpointStore, checkpointer: SqliteSaver):
    """Build the 5-agent LangGraph workflow with durable SQLite checkpoints."""
    run_id = checkpoints.run_id
    run_dir = checkpoints.run_dir
    audio_dir = run_dir / "audio"
    media_dir = run_dir / "media"
    script_path = run_dir / "solution_video.py"
    for directory in (run_dir, run_dir / "agents", audio_dir, media_dir):
        directory.mkdir(parents=True, exist_ok=True)

    def node_entry(state: DidacticsState) -> dict[str, Any]:
        return {}

    def route_entry(state: DidacticsState) -> str:
        target = determine_entry_node(state, checkpoints)
        _progress(run_id, f"LangGraph entry node -> {target}")
        return target

    def node_fetch_problem(state: DidacticsState) -> dict[str, Any]:
        cached = checkpoints.load_json("problem")
        if cached is not None:
            problem_data = cached["problem"]
            _progress(run_id, "Problem restored from checkpoint.")
        else:
            checkpoints.begin_stage("problem_fetch")
            _progress(run_id, f"Fetching LeetCode problem {state['problem_number']}.")
            problem_data = fetch_problem(state["problem_number"], language=state["language"], save_dir=None)
            checkpoints.save_json("problem", {"problem": problem_data}, "problem_fetched")
        problem_text = problem_data if isinstance(problem_data, str) else json.dumps(
            problem_data, ensure_ascii=False, default=str
        )
        return {"problem_data": problem_data, "problem_text": problem_text}

    def node_solver(state: DidacticsState) -> dict[str, Any]:
        cached = checkpoints.load_json("solver")
        if cached is not None:
            _progress(run_id, "[CACHE] solver: restored saved output.")
            return {"solver": SolverOutput.model_validate(cached).model_dump(mode="json")}
        checkpoints.begin_stage("solver")
        _progress(run_id, "[START] solver.")
        result = run_solver_agent(state["problem_text"], state["language"])
        dumped = result.model_dump(mode="json")
        checkpoints.save_json("solver", dumped, "solver_completed")
        return {"solver": dumped}

    def node_teaching(state: DidacticsState) -> dict[str, Any]:
        cached = checkpoints.load_json("teaching")
        if cached is not None:
            _progress(run_id, "[CACHE] teaching: restored saved output.")
            return {"teaching": TeachingOutput.model_validate(cached).model_dump(mode="json")}
        checkpoints.begin_stage("teaching")
        _progress(run_id, "[START] teaching.")
        solver = SolverOutput.model_validate(state["solver"])
        result = run_teaching_agent(state["problem_text"], solver)
        dumped = result.model_dump(mode="json")
        checkpoints.save_json("teaching", dumped, "teaching_completed")
        return {"teaching": dumped}

    def node_storyboard(state: DidacticsState) -> dict[str, Any]:
        cached = checkpoints.load_json("storyboard")
        if cached is not None:
            _progress(run_id, "[CACHE] storyboard: restored saved output.")
            return {"storyboard": StoryboardOutput.model_validate(cached).model_dump(mode="json")}
        checkpoints.begin_stage("storyboard")
        _progress(run_id, "[START] storyboard.")
        teaching = TeachingOutput.model_validate(state["teaching"])
        solver = SolverOutput.model_validate(state["solver"])
        result = run_storyboard_agent(teaching, solver)
        dumped = result.model_dump(mode="json")
        checkpoints.save_json("storyboard", dumped, "storyboard_completed")
        return {"storyboard": dumped}

    def node_audio(state: DidacticsState) -> dict[str, Any]:
        storyboard = StoryboardOutput.model_validate(state["storyboard"])
        existing = checkpoints.load_json("audio_manifest") or []
        expected_indexes = {s.scene_index for s in storyboard.scenes}
        by_idx = {item["scene_index"]: item for item in existing}
        missing = [
            idx for idx in sorted(expected_indexes)
            if idx not in by_idx or not Path(by_idx[idx].get("audio_path", "")).exists()
        ]
        if existing and not missing:
            _progress(run_id, "All scene audio restored from checkpoint; skipping TTS.")
            return {"audio_manifest": existing}
        checkpoints.begin_stage("audio")
        _progress(run_id, f"Generating audio for {len(missing)} scene(s).")
        manifest = synthesize_scene_audio(
            storyboard,
            audio_dir / f"lc_{state['problem_number']:04d}",
            provider=state.get("voice_provider", "gtts"),
            fallback_to_gtts=True,
            scene_indices=missing,
            existing_manifest=existing,
            checkpoint_callback=lambda val: checkpoints.save_json(
                "audio_manifest", val, "audio_scene_completed", advance_checkpoint=False
            ),
        )
        checkpoints.save_json("audio_manifest", manifest, "audio_synthesized")
        return {"audio_manifest": manifest}

    def node_animator(state: DidacticsState) -> dict[str, Any]:
        storyboard = StoryboardOutput.model_validate(state["storyboard"])
        audio_manifest = state.get("audio_manifest") or checkpoints.load_json("audio_manifest") or []
        prev_code = state.get("animation_source") or checkpoints.load_text("animation_source") or ""
        feedback = state.get("error_feedback", "")
        targets = set(int(i) for i in (state.get("target_scenes") or [])) or None

        _progress(
            run_id,
            f"Animator stage: restoring valid scenes and regenerating "
            f"{'targets=' + str(sorted(targets)) if targets else 'missing/invalid scenes'}.",
        )
        code = run_animator_agent(
            storyboard,
            audio_manifest,
            feedback,
            prev_code,
            checkpoint_store=checkpoints,
            target_scenes=targets,
        )
        script_path.write_text(code, encoding="utf-8")
        checkpoints.save_text("animation_source", code, "animation_source_saved")
        checkpoints.update_state(flagged_scenes=[])
        return {
            "animation_source": code,
            "source_hash": sha256_text(code),
            "target_scenes": [],
            "error_feedback": "",
            "repair_needed": False,
        }

    def node_syntax_and_render(state: DidacticsState) -> dict[str, Any]:
        code = state.get("animation_source") or checkpoints.load_text("animation_source") or ""
        if code and not script_path.exists():
            script_path.write_text(code, encoding="utf-8")
        storyboard = StoryboardOutput.model_validate(state["storyboard"])
        audio_manifest = state.get("audio_manifest") or checkpoints.load_json("audio_manifest") or []
        attempt_num = int(state.get("review_attempts", checkpoints.state().get("review_attempts", 0))) + 1

        checkpoints.begin_stage("syntax_and_render")
        syntax_ok, syntax_error = check_syntax(script_path)
        can_reuse, last_quality, last_log = _render_cache_valid(checkpoints, code)
        current_hash = sha256_text(code)

        if not syntax_ok:
            render_ok, render_log = False, f"Python syntax check failed:\n{syntax_error}"
            _progress(run_id, "Syntax preflight failed; Review Agent will emit zero-token diagnostics.")
        elif can_reuse:
            render_ok, render_log = True, last_log
            _progress(run_id, "Reusing cached rendered video matching exact animation source hash.")
        else:
            _progress(run_id, f"Rendering Manim video into {media_dir} (attempt {attempt_num}).")
            render_ok, render_log = render_manim_video(script_path, media_dir)
            _progress(run_id, "Manim render completed." if render_ok else "Manim render failed.")

        quality_report = build_quality_report(
            code, script_path, media_dir, audio_manifest,
            len(storyboard.scenes), syntax_ok, render_ok,
        )
        checkpoints.save_json("quality_report", quality_report, f"quality_attempt_{attempt_num}")
        checkpoints.save_text("render_log", render_log, f"render_log_attempt_{attempt_num}")
        render_hash = current_hash if (render_ok and quality_report.get("render_passed")) else ""
        checkpoints.update_state(render_source_hash=render_hash)
        return {
            "syntax_ok": syntax_ok,
            "render_ok": render_ok,
            "render_log": render_log,
            "render_source_hash": render_hash,
            "quality_report": quality_report,
        }

    def node_review(state: DidacticsState) -> dict[str, Any]:
        storyboard = StoryboardOutput.model_validate(state["storyboard"])
        audio_manifest = state.get("audio_manifest") or checkpoints.load_json("audio_manifest") or []
        code = state.get("animation_source") or checkpoints.load_text("animation_source") or ""
        render_log = state.get("render_log") or checkpoints.load_text("render_log") or ""
        quality_report = state.get("quality_report") or checkpoints.load_json("quality_report") or {}
        total_attempt = int(state.get("review_attempts", checkpoints.state().get("review_attempts", 0))) + 1
        retry_budget_end = int(state.get("retry_budget_end", total_attempt))

        checkpoints.begin_stage("review")
        _progress(run_id, f"Review Agent attempt {total_attempt} (budget cap={retry_budget_end}).")
        review = run_review_agent(storyboard, audio_manifest, code, render_log, quality_report)
        review_dump = review.model_dump(mode="json")
        checkpoints.save_json("review", review_dump, "review_completed")
        checkpoints.update_state(review_attempts=total_attempt)

        if review.approved and quality_report.get("required_checks_passed"):
            _progress(run_id, "Review approved and all deterministic quality gates passed.")
            checkpoints.mark_completed()
            return {
                "review": review_dump,
                "review_attempts": total_attempt,
                "repair_needed": False,
                "status": "completed",
                "video_path": quality_report.get("video_check", {}).get("video_path"),
            }

        flagged = extract_flagged_scenes(review)
        if not flagged:
            tb_scene = extract_failing_scene(render_log, code)
            if tb_scene is not None:
                flagged = [tb_scene]

        error_feedback = (
            "Review rejected this render. Repair ONLY affected scene(s) where evidence identifies them. "
            + review.model_dump_json()
        )
        checkpoints.update_state(flagged_scenes=flagged, last_error=error_feedback[-4000:])

        if total_attempt >= retry_budget_end:
            msg = (
                f"Rendering/review did not pass after {total_attempt} attempt(s) "
                f"(resume with --resume_run {run_id} to continue from scenes {flagged or 'missing'}). "
                f"Last review: {json.dumps(review_dump, ensure_ascii=False)}"
            )
            checkpoints.mark_failed(msg, stage="review")
            return {
                "review": review_dump,
                "review_attempts": total_attempt,
                "target_scenes": flagged,
                "error_feedback": error_feedback,
                "repair_needed": False,
                "status": "failed",
                "error": msg,
            }

        checkpoints.update_state(status="running", current_stage="animator_repair")
        _progress(run_id, f"Review rejected; routing targeted repair to animator (scenes={flagged or 'auto'}).")
        return {
            "review": review_dump,
            "review_attempts": total_attempt,
            "target_scenes": flagged,
            "error_feedback": error_feedback,
            "repair_needed": True,
            "status": "running",
        }

    def route_after_review(state: DidacticsState) -> Literal["repair", "end"]:
        return "repair" if state.get("repair_needed") else "end"

    graph = StateGraph(DidacticsState)
    graph.add_node("entry", node_entry)
    graph.add_node("fetch_problem", node_fetch_problem)
    graph.add_node("solver", node_solver)
    graph.add_node("teaching", node_teaching)
    graph.add_node("storyboard", node_storyboard)
    graph.add_node("audio", node_audio)
    graph.add_node("animator", node_animator)
    graph.add_node("syntax_and_render", node_syntax_and_render)
    graph.add_node("review", node_review)

    graph.add_edge(START, "entry")
    graph.add_conditional_edges(
        "entry",
        route_entry,
        {
            "fetch_problem": "fetch_problem",
            "solver": "solver",
            "teaching": "teaching",
            "storyboard": "storyboard",
            "audio": "audio",
            "animator": "animator",
            "syntax_and_render": "syntax_and_render",
            "review": "review",
        },
    )
    graph.add_edge("fetch_problem", "solver")
    graph.add_edge("solver", "teaching")
    graph.add_edge("teaching", "storyboard")
    graph.add_edge("storyboard", "audio")
    graph.add_edge("audio", "animator")
    graph.add_edge("animator", "syntax_and_render")
    graph.add_edge("syntax_and_render", "review")
    graph.add_conditional_edges(
        "review",
        route_after_review,
        {"repair": "animator", "end": END},
    )
    return graph.compile(checkpointer=checkpointer)


def run_langgraph_pipeline(
    checkpoints: CheckpointStore,
    *,
    problem_number: int,
    language: str,
    voice_provider: str,
    max_retries: int = 3,
    from_stage: str = "auto",
    repair_scenes: list[int] | None = None,
) -> DidacticsState:
    """Execute or durably resume the pipeline using SQLite-backed LangGraph state."""
    db_path = checkpoints.run_dir / "langgraph_state.sqlite"
    conn = sqlite3.connect(str(db_path), check_same_thread=False)
    try:
        saver = SqliteSaver(conn)
        saver.setup()
        app = build_didactics_graph(checkpoints, saver)
        config: dict[str, Any] = {
            "configurable": {"thread_id": checkpoints.run_id},
            "recursion_limit": max(30, max_retries * 6 + 15),
        }
        initial_state = hydrate_resume_state(
            checkpoints,
            problem_number=problem_number,
            language=language,
            voice_provider=voice_provider,
            max_retries=max_retries,
            from_stage=from_stage,
            repair_scenes=repair_scenes,
        )
        return app.invoke(initial_state, config=config)
    finally:
        conn.close()
