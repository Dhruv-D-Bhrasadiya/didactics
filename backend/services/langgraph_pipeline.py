"""LangGraph-orchestrated Didactics pipeline.

Graph topology:
  fetch_problem -> solve -> trace_verify -(retry)-> solve
                                        -> pedagogy_plan -> script_write -> storyboard
                                        -> produce_media (parallel TTS + Scene Builder)
                                        -> render_scenes (isolated per-scene Manim render + cache)
                                        -> audio_mix_mux (ffmpeg normalize + pad + SRT/VTT + concat)
                                        -> qa_critic -(repair ticket)-> solve | storyboard | script_write | produce_media
                                                     -(approved / budget exhausted)-> END
"""
from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Any, Literal, TypedDict

from langgraph.graph import END, START, StateGraph

from backend.agents.animator_agent import run_animator_agent, write_scene_wrappers
from backend.agents.pedagogy_agent import run_pedagogy_agent
from backend.agents.review_agent import extract_repair_routes, run_review_agent
from backend.agents.script_writer_agent import compose_teaching_output, run_script_writer_agent
from backend.agents.solver_agent import run_solver_agent
from backend.agents.storyboard_agent import run_storyboard_agent
from backend.schemas.pedagogy_schema import PedagogyPlanOutput
from backend.schemas.script_writer_schema import ScriptWriterOutput
from backend.schemas.solver_schema import SolverOutput
from backend.schemas.storyboard_schema import StoryboardOutput
from backend.schemas.teaching_schema import TeachingOutput
from backend.schemas.tracer_schema import TracerReport
from backend.services.audio_mixer import mix_and_mux_scenes
from backend.services.checkpoints import CheckpointStore
from backend.services.deterministic_tracer import verify_solver_output
from backend.services.leetcode_source import fetch_problem
from backend.services.manim_runner import (
    check_syntax,
    extract_failing_scene,
    find_rendered_scene_clip,
    render_manim_video,
    render_scene_video,
)
from backend.services.observability import get_llm_callbacks
from backend.services.quality_checks import build_quality_report
from backend.services.tts import synthesize_scene_audio


class DidacticsState(TypedDict, total=False):
    run_id: str
    run_dir: str
    problem_number: int
    language: str
    voice_provider: str
    tts_model: str | None
    tts_voice: str | None
    fallback_to_gtts: bool
    quality: str
    mux_mode: str
    max_retries: int
    max_solver_retries: int

    problem_data: dict[str, Any]
    problem_text: str
    solver: dict[str, Any]
    tracer: dict[str, Any]
    solver_feedback: str
    solver_attempts: int

    pedagogy: dict[str, Any]
    script: dict[str, Any]
    teaching: dict[str, Any]
    storyboard: dict[str, Any]

    audio_manifest: list[dict[str, Any]]
    animation_source: str
    scene_clips: dict[str, str]
    render_ok: bool
    render_log: str
    mux_manifest: dict[str, Any]
    quality_report: dict[str, Any]
    review: dict[str, Any]

    review_attempts: int
    repair_route: str
    target_scenes: list[int]
    target_audio_scenes: list[int]
    repair_feedback: str
    status: str
    final_video: str | None
    error: str


def _progress(run_id: str, message: str) -> None:
    stamp = datetime.now().strftime("%H:%M:%S")
    print(f"[{stamp}] [{run_id}] {message}", flush=True)


def build_didactics_graph(checkpoints: CheckpointStore):
    """Build and compile the stateful LangGraph workflow bound to a run CheckpointStore."""
    run_id = checkpoints.run_id
    run_dir = checkpoints.run_dir
    audio_dir = run_dir / "audio"
    media_dir = run_dir / "media"
    wrappers_dir = run_dir / "scene_wrappers"
    script_path = run_dir / "solution_video.py"
    for directory in (run_dir, run_dir / "agents", audio_dir, media_dir, wrappers_dir):
        directory.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------------
    # Node 1: Fetch canonical LeetCode problem (untouched input adapter)
    # ------------------------------------------------------------------
    def node_fetch_problem(state: DidacticsState) -> dict[str, Any]:
        cached = checkpoints.load_json("problem")
        if cached is not None:
            problem_data = cached["problem"]
            checkpoints.save_json("problem", cached, "problem_restored", advance_checkpoint=False)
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

    # ------------------------------------------------------------------
    # Node 2: Solver Agent (supports tracer-guided repair retries)
    # ------------------------------------------------------------------
    def node_solve(state: DidacticsState) -> dict[str, Any]:
        feedback = state.get("solver_feedback", "")
        attempts = int(state.get("solver_attempts", checkpoints.state().get("solver_attempts", 0)))
        if not feedback:
            cached = checkpoints.load_json("solver")
            if cached is not None:
                _progress(run_id, "Solver restored from checkpoint.")
                return {"solver": cached, "solver_attempts": attempts}

        prev_model = SolverOutput.model_validate(state["solver"]) if state.get("solver") else None
        checkpoints.begin_stage("solver")
        attempts += 1
        _progress(run_id, f"Solver stage (attempt {attempts}).")
        result = run_solver_agent(
            state["problem_text"],
            state["language"],
            verification_feedback=feedback,
            previous_solution=prev_model,
        )
        dumped = result.model_dump(mode="json")
        checkpoints.save_json("solver", dumped, "solver_completed")
        checkpoints.update_state(solver_attempts=attempts)
        # Invalidate downstream tracer on new solution
        return {"solver": dumped, "solver_attempts": attempts, "solver_feedback": "", "tracer": {}}

    # ------------------------------------------------------------------
    # Node 3: Deterministic Tracer (Code Sandbox for py/java/c/c++)
    # ------------------------------------------------------------------
    def node_trace_verify(state: DidacticsState) -> dict[str, Any]:
        solver = SolverOutput.model_validate(state["solver"])
        checkpoints.begin_stage("tracer")
        _progress(run_id, f"Running deterministic tracer sandbox ({state['language']}).")
        report = verify_solver_output(
            state["problem_number"],
            state.get("problem_data"),
            solver,
            state["language"],
        )
        dumped = report.model_dump(mode="json")
        checkpoints.save_json("tracer", dumped, "tracer_completed")
        _progress(run_id, f"Tracer: {report.summary}")
        feedback = ""
        if report.sandbox_available and not report.all_passed:
            feedback = report.to_solver_feedback()
        return {"tracer": dumped, "solver_feedback": feedback}

    def route_after_trace(state: DidacticsState) -> Literal["retry_solve", "continue"]:
        report = TracerReport.model_validate(state["tracer"]) if state.get("tracer") else None
        max_solver_retries = int(state.get("max_solver_retries", 2))
        attempts = int(state.get("solver_attempts", 1))
        if (
            report is not None
            and report.sandbox_available
            and not report.all_passed
            and attempts <= max_solver_retries
        ):
            _progress(run_id, f"Tracer failed; routing back to Solver for repair ({attempts}/{max_solver_retries}).")
            return "retry_solve"
        return "continue"

    # ------------------------------------------------------------------
    # Node 4: Pedagogy / Story Planner Agent
    # ------------------------------------------------------------------
    def node_pedagogy_plan(state: DidacticsState) -> dict[str, Any]:
        cached = checkpoints.load_json("pedagogy")
        if cached is not None and not state.get("repair_feedback"):
            _progress(run_id, "Pedagogy plan restored from checkpoint.")
            return {"pedagogy": cached}
        solver = SolverOutput.model_validate(state["solver"])
        tracer = TracerReport.model_validate(state["tracer"]) if state.get("tracer") else None
        checkpoints.begin_stage("pedagogy")
        _progress(run_id, "Pedagogy / Story Planner stage.")
        plan = run_pedagogy_agent(
            state["problem_text"],
            solver,
            tracer_report=tracer,
            feedback=state.get("repair_feedback", "") if state.get("repair_route") == "pedagogy" else "",
        )
        dumped = plan.model_dump(mode="json")
        checkpoints.save_json("pedagogy", dumped, "pedagogy_completed")
        return {"pedagogy": dumped}

    # ------------------------------------------------------------------
    # Node 5: Script Writer Agent -> composes TeachingOutput
    # ------------------------------------------------------------------
    def node_script_write(state: DidacticsState) -> dict[str, Any]:
        cached_script = checkpoints.load_json("script")
        cached_teaching = checkpoints.load_json("teaching")
        if cached_script is not None and cached_teaching is not None and state.get("repair_route") != "script_writer":
            _progress(run_id, "Script & teaching artifacts restored from checkpoint.")
            return {"script": cached_script, "teaching": cached_teaching}

        pedagogy = PedagogyPlanOutput.model_validate(state["pedagogy"])
        solver = SolverOutput.model_validate(state["solver"])
        checkpoints.begin_stage("script")
        _progress(run_id, "Script Writer stage.")
        script = run_script_writer_agent(
            pedagogy,
            solver,
            feedback=state.get("repair_feedback", "") if state.get("repair_route") == "script_writer" else "",
        )
        teaching = compose_teaching_output(pedagogy, script)
        s_dump = script.model_dump(mode="json")
        t_dump = teaching.model_dump(mode="json")
        checkpoints.save_json("script", s_dump, "script_completed")
        checkpoints.save_json("teaching", t_dump, "teaching_completed")
        return {"script": s_dump, "teaching": t_dump, "repair_route": ""}

    # ------------------------------------------------------------------
    # Node 6: Visual Director (Storyboard with single-scene repair)
    # ------------------------------------------------------------------
    def node_storyboard(state: DidacticsState) -> dict[str, Any]:
        cached = checkpoints.load_json("storyboard")
        if cached is not None and state.get("repair_route") != "storyboard":
            _progress(run_id, "Storyboard restored from checkpoint.")
            return {"storyboard": cached}
        teaching = TeachingOutput.model_validate(state["teaching"])
        solver = SolverOutput.model_validate(state["solver"])
        tracer = TracerReport.model_validate(state["tracer"]) if state.get("tracer") else None
        checkpoints.begin_stage("storyboard")
        _progress(run_id, "Visual Director (storyboard) stage.")
        board = run_storyboard_agent(
            teaching,
            solver,
            tracer_report=tracer,
            feedback=state.get("repair_feedback", "") if state.get("repair_route") == "storyboard" else "",
        )
        dumped = board.model_dump(mode="json")
        checkpoints.save_json("storyboard", dumped, "storyboard_completed")
        return {"storyboard": dumped, "repair_route": ""}

    # ------------------------------------------------------------------
    # Node 7: Parallel Audio TTS + Scene Builder (Animator)
    # ------------------------------------------------------------------
    def node_produce_media(state: DidacticsState) -> dict[str, Any]:
        storyboard = StoryboardOutput.model_validate(state["storyboard"])
        voice_provider = state.get("voice_provider", "gtts")
        tts_model = state.get("tts_model")
        tts_voice = state.get("tts_voice")
        fallback_to_gtts = bool(state.get("fallback_to_gtts", True))
        mux_mode = state.get("mux_mode", "external")
        repair_route = state.get("repair_route", "")
        target_audio = set(state.get("target_audio_scenes") or [])
        target_anim = set(state.get("target_scenes") or [])
        error_feedback = state.get("repair_feedback", "")

        def _run_audio() -> list[dict]:
            existing = checkpoints.load_json("audio_manifest") or []
            audio_by_idx = {item["scene_index"]: item for item in existing}
            expected = [s.scene_index for s in storyboard.scenes]
            missing = [
                idx for idx in expected
                if idx not in audio_by_idx or not Path(audio_by_idx[idx].get("audio_path", "")).exists()
            ]
            if repair_route == "audio" and target_audio:
                needed = sorted(target_audio & set(expected))
            else:
                needed = sorted(missing)
            if not needed and existing:
                _progress(run_id, "All scene audio restored from cache.")
                return existing
            checkpoints.begin_stage("audio")
            _progress(run_id, f"Synthesizing audio for {len(needed)} scene(s) via {voice_provider}.")
            manifest = synthesize_scene_audio(
                storyboard,
                audio_dir / f"lc_{state['problem_number']:04d}",
                provider=voice_provider,  # type: ignore[arg-type]
                voice_id=tts_voice,
                model_id=tts_model,
                fallback_to_gtts=fallback_to_gtts,
                scene_indices=needed,
                existing_manifest=existing,
                checkpoint_callback=lambda val: checkpoints.save_json(
                    "audio_manifest", val, "audio_scene_completed", advance_checkpoint=False
                ),
            )
            checkpoints.save_json("audio_manifest", manifest, "audio_synthesized")
            return manifest

        # Audio runs first ONLY if mux_mode == manim_embedded and audio paths aren't cached yet
        # OR when external muxing runs in parallel after word timestamps aren't hard-blocked.
        # Here we run TTS first so Scene Builder gets exact measured audio durations & word alignment
        # on the very first pass, AND parallelize all Scene Builder calls across scenes!
        existing_manifest = checkpoints.load_json("audio_manifest") or []
        audio_ready = bool(existing_manifest) and all(
            any(a["scene_index"] == s.scene_index and Path(a.get("audio_path", "")).exists() for a in existing_manifest)
            for s in storyboard.scenes
        ) and not (repair_route == "audio" and target_audio)

        if audio_ready or mux_mode == "external":
            # In external mux mode with cached audio, both can safely run concurrently.
            if audio_ready and repair_route == "animator":
                audio_manifest = existing_manifest
                prev_code = state.get("animation_source") or checkpoints.load_text("animation_source") or ""
                code = run_animator_agent(
                    storyboard,
                    audio_manifest,
                    error_feedback,
                    prev_code,
                    checkpoint_store=checkpoints,
                    mux_mode=mux_mode,
                    target_scenes=target_anim or None,
                )
            else:
                audio_manifest = _run_audio()
                prev_code = state.get("animation_source") or checkpoints.load_text("animation_source") or ""
                code = run_animator_agent(
                    storyboard,
                    audio_manifest,
                    error_feedback if repair_route == "animator" else "",
                    prev_code,
                    checkpoint_store=checkpoints,
                    mux_mode=mux_mode,
                    target_scenes=target_anim if repair_route == "animator" and target_anim else None,
                )
        else:
            with ThreadPoolExecutor(max_workers=2) as pool:
                audio_future = pool.submit(_run_audio)
                audio_manifest = audio_future.result()
            prev_code = state.get("animation_source") or checkpoints.load_text("animation_source") or ""
            code = run_animator_agent(
                storyboard,
                audio_manifest,
                error_feedback if repair_route == "animator" else "",
                prev_code,
                checkpoint_store=checkpoints,
                mux_mode=mux_mode,
                target_scenes=target_anim if repair_route == "animator" and target_anim else None,
            )

        script_path.write_text(code, encoding="utf-8")
        checkpoints.save_text("animation_source", code, "animation_source_saved")
        return {
            "audio_manifest": audio_manifest,
            "animation_source": code,
            "repair_route": "",
        }

    # ------------------------------------------------------------------
    # Node 8: Per-scene isolated Manim render with clip caching
    # ------------------------------------------------------------------
    def node_render_scenes(state: DidacticsState) -> dict[str, Any]:
        storyboard = StoryboardOutput.model_validate(state["storyboard"])
        quality = state.get("quality", "ql")
        mux_mode = state.get("mux_mode", "external")
        code = state.get("animation_source") or checkpoints.load_text("animation_source") or ""
        checkpoints.begin_stage("syntax_and_render")

        syntax_ok, syntax_error = check_syntax(script_path)
        if not syntax_ok:
            msg = f"Python syntax check failed:\n{syntax_error}"
            failing = extract_failing_scene(msg, code)
            checkpoints.save_text("render_log", msg, "render_syntax_failed")
            return {
                "render_ok": False,
                "render_log": msg,
                "scene_clips": dict(state.get("scene_clips") or {}),
                "target_scenes": [failing] if failing else [],
            }

        saved_anim = checkpoints.load_json("animator") or {}
        methods = saved_anim.get("scene_methods") or {}

        # Per-scene isolated wrapper rendering (caches every passing scene clip!)
        if mux_mode == "external" and methods:
            wrapper_map = write_scene_wrappers(storyboard, methods, wrappers_dir)
            existing_clips = dict(state.get("scene_clips") or {})
            rebuilt_set = set(state.get("target_scenes") or [])
            logs: list[str] = []
            all_ok = True
            failed_indices: list[int] = []

            for scene in storyboard.scenes:
                idx = scene.scene_index
                wrapper_path, cls_name = wrapper_map[idx]
                cached_clip = find_rendered_scene_clip(media_dir, cls_name)
                if (
                    idx not in rebuilt_set
                    and (str(idx) in existing_clips and Path(existing_clips[str(idx)]).exists())
                ):
                    _progress(run_id, f"Scene {idx}: reusing cached rendered clip.")
                    continue
                if idx not in rebuilt_set and cached_clip and cached_clip.exists():
                    existing_clips[str(idx)] = str(cached_clip.resolve())
                    _progress(run_id, f"Scene {idx}: restored rendered clip from disk.")
                    continue
                _progress(run_id, f"Rendering isolated scene {idx} ({cls_name}).")
                ok, clip, log = render_scene_video(wrapper_path, cls_name, media_dir, quality=quality)
                logs.append(f"=== Scene {idx} ({cls_name}) ===\n{log}")
                if ok and clip is not None:
                    existing_clips[str(idx)] = str(clip.resolve())
                else:
                    all_ok = False
                    failed_indices.append(idx)
                    _progress(run_id, f"Scene {idx} render FAILED; other scenes remain cached.")

            combined_log = "\n".join(logs)
            checkpoints.save_text("render_log", combined_log, "render_log_saved")
            checkpoints.update_state(rendered_scenes=sorted(int(k) for k in existing_clips))
            return {
                "render_ok": all_ok,
                "render_log": combined_log,
                "scene_clips": existing_clips,
                "target_scenes": failed_indices,
            }

        # Fallback: classic single-script LeetCodeExplanation render
        _progress(run_id, f"Rendering single Manim video into {media_dir}.")
        ok, log = render_manim_video(script_path, media_dir, quality=quality)
        checkpoints.save_text("render_log", log, "render_log_saved")
        failing = None if ok else extract_failing_scene(log, code)
        return {
            "render_ok": ok,
            "render_log": log,
            "scene_clips": {},
            "target_scenes": [failing] if failing else [],
        }

    # ------------------------------------------------------------------
    # Node 9: Audio Mixer & Final Mux (ffmpeg non-truncating mux + SRT/VTT)
    # ------------------------------------------------------------------
    def node_audio_mix_mux(state: DidacticsState) -> dict[str, Any]:
        mux_mode = state.get("mux_mode", "external")
        if mux_mode != "external" or not state.get("render_ok"):
            return {"mux_manifest": None}
        clips = {int(k): Path(v) for k, v in (state.get("scene_clips") or {}).items()}
        if not clips:
            return {"mux_manifest": None}
        checkpoints.begin_stage("audio_mix_mux")
        _progress(run_id, "Mixing narration audio, generating captions, and muxing final MP4.")
        mux_manifest = mix_and_mux_scenes(
            clips,
            state.get("audio_manifest") or [],
            media_dir,
        )
        checkpoints.save_json("mux_manifest", mux_manifest, "mux_completed")
        if mux_manifest.get("mux_passed"):
            _progress(run_id, f"Final video ready: {mux_manifest.get('final_video_path')}")
        else:
            _progress(run_id, f"Mux note: {mux_manifest.get('error', 'incomplete')}")
        return {"mux_manifest": mux_manifest}

    # ------------------------------------------------------------------
    # Node 10: Vision QA Critic & Repair Ticket Router
    # ------------------------------------------------------------------
    def node_qa_critic(state: DidacticsState) -> dict[str, Any]:
        storyboard = StoryboardOutput.model_validate(state["storyboard"])
        audio_manifest = state.get("audio_manifest") or []
        code = state.get("animation_source") or ""
        render_ok = bool(state.get("render_ok"))
        render_log = state.get("render_log") or ""
        mux_mode = state.get("mux_mode", "external")
        clips = {int(k): Path(v) for k, v in (state.get("scene_clips") or {}).items()}
        mux_manifest = state.get("mux_manifest")
        attempts = int(state.get("review_attempts", checkpoints.state().get("review_attempts", 0))) + 1

        syntax_ok, _ = check_syntax(script_path)
        quality_report = build_quality_report(
            code,
            script_path,
            media_dir,
            audio_manifest,
            len(storyboard.scenes),
            syntax_ok,
            render_ok,
            scene_clips=clips or None,
            mux_manifest=mux_manifest,
            mux_mode=mux_mode,
        )
        checkpoints.save_json("quality_report", quality_report, f"quality_attempt_{attempts}")

        checkpoints.begin_stage("review")
        _progress(run_id, f"Vision QA Critic attempt {attempts}.")
        review = run_review_agent(storyboard, audio_manifest, code, render_log, quality_report)
        review_dump = review.model_dump(mode="json")
        checkpoints.save_json("review", review_dump, "review_completed")
        checkpoints.update_state(review_attempts=attempts)

        if review.approved and quality_report.get("required_checks_passed"):
            _progress(run_id, "Review APPROVED and all deterministic quality gates passed.")
            checkpoints.mark_completed()
            final_video = (
                (mux_manifest or {}).get("final_video_path")
                or quality_report.get("video_check", {}).get("video_path")
            )
            return {
                "quality_report": quality_report,
                "review": review_dump,
                "review_attempts": attempts,
                "status": "completed",
                "repair_route": "done",
                "final_video": final_video,
            }

        max_retries = int(state.get("max_retries", 3))
        if attempts >= max_retries:
            err = (
                f"Rendering/review did not pass after {max_retries} attempt(s). "
                f"Last review: {json.dumps(review_dump, ensure_ascii=False)}"
            )
            checkpoints.mark_failed(err, stage="review")
            return {
                "quality_report": quality_report,
                "review": review_dump,
                "review_attempts": attempts,
                "status": "failed",
                "repair_route": "failed",
                "error": err,
            }

        routes = extract_repair_routes(review)
        # Preserve failing render scene indices if reviewer didn't pinpoint them
        anim_targets = sorted(routes["animator"] | set(state.get("target_scenes") or []))
        audio_targets = sorted(routes["audio"])
        feedback = (
            "Vision QA rejected this attempt. Fix ONLY the targeted defects below:\n"
            + review.model_dump_json()
        )
        if routes["solver"]:
            next_route = "solver"
        elif routes["script_writer"]:
            next_route = "script_writer"
        elif routes["storyboard"]:
            next_route = "storyboard"
        elif audio_targets:
            next_route = "audio"
        else:
            next_route = "animator"

        checkpoints.update_state(
            status="running",
            current_stage=f"{next_route}_repair",
            last_error=feedback[-4000:],
        )
        _progress(run_id, f"QA rejected; routing repair to '{next_route}' (scenes={anim_targets or audio_targets}).")
        return {
            "quality_report": quality_report,
            "review": review_dump,
            "review_attempts": attempts,
            "repair_route": next_route,
            "target_scenes": anim_targets,
            "target_audio_scenes": audio_targets,
            "repair_feedback": feedback,
            "solver_feedback": feedback if next_route == "solver" else "",
        }

    def route_after_qa(state: DidacticsState) -> str:
        r = state.get("repair_route", "failed")
        if r == "done":
            return "done"
        if r == "solver":
            return "repair_solver"
        if r == "storyboard":
            return "repair_storyboard"
        if r == "script_writer":
            return "repair_script"
        if r in {"audio", "animator"}:
            return "repair_media"
        return "failed"

    graph = StateGraph(DidacticsState)
    graph.add_node("fetch_problem", node_fetch_problem)
    graph.add_node("solve", node_solve)
    graph.add_node("trace_verify", node_trace_verify)
    graph.add_node("pedagogy_plan", node_pedagogy_plan)
    graph.add_node("script_write", node_script_write)
    graph.add_node("storyboard", node_storyboard)
    graph.add_node("produce_media", node_produce_media)
    graph.add_node("render_scenes", node_render_scenes)
    graph.add_node("audio_mix_mux", node_audio_mix_mux)
    graph.add_node("qa_critic", node_qa_critic)

    graph.add_edge(START, "fetch_problem")
    graph.add_edge("fetch_problem", "solve")
    graph.add_edge("solve", "trace_verify")
    graph.add_conditional_edges(
        "trace_verify",
        route_after_trace,
        {"retry_solve": "solve", "continue": "pedagogy_plan"},
    )
    graph.add_edge("pedagogy_plan", "script_write")
    graph.add_edge("script_write", "storyboard")
    graph.add_edge("storyboard", "produce_media")
    graph.add_edge("produce_media", "render_scenes")
    graph.add_edge("render_scenes", "audio_mix_mux")
    graph.add_edge("audio_mix_mux", "qa_critic")
    graph.add_conditional_edges(
        "qa_critic",
        route_after_qa,
        {
            "done": END,
            "failed": END,
            "repair_solver": "solve",
            "repair_storyboard": "storyboard",
            "repair_script": "script_write",
            "repair_media": "produce_media",
        },
    )

    try:
        from langgraph.checkpoint.memory import MemorySaver
        return graph.compile(checkpointer=MemorySaver())
    except Exception:
        return graph.compile()


def run_langgraph_pipeline(
    checkpoints: CheckpointStore,
    initial_state: DidacticsState,
) -> DidacticsState:
    app = build_didactics_graph(checkpoints)
    config: dict[str, Any] = {
        "configurable": {"thread_id": checkpoints.run_id},
        "recursion_limit": 50,
        "callbacks": get_llm_callbacks(),
        "run_name": f"didactics.pipeline.{checkpoints.run_id}",
    }
    return app.invoke(initial_state, config=config)
