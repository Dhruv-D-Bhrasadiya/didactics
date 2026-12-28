from pathlib import Path

from backend.schemas.pedagogy_schema import PedagogyBeatOutline, PedagogyPlanOutput, PedagogySection
from backend.schemas.review_schema import AnimationReviewOutput, RepairTicket
from backend.schemas.script_writer_schema import ScriptWriterOutput, StageNarrationScript
from backend.schemas.solver_schema import ApproachSolution, EdgeCase, SolverOutput
from backend.schemas.storyboard_schema import (
    AnimationBeat,
    ScenePlan,
    StoryboardFeasibilityCheck,
    StoryboardOutput,
    VisualComplexityPlan,
    VisualContinuityPlan,
    VisualElement,
    VisualTheme,
)
from backend.schemas.teaching_schema import TeachingAccuracyCheck, TeachingStageName
from backend.services import langgraph_pipeline as lg
from backend.services.checkpoints import CheckpointStore


def _minimal_storyboard() -> StoryboardOutput:
    return StoryboardOutput(
        video_title="Two Sum",
        visual_theme=VisualTheme(data_structure_metaphor="Indexed array."),
        visual_continuity=VisualContinuityPlan(
            persistent_elements=["arr"],
            layout_rules=["Keep left_canvas and right_code_panel separate."],
            state_carryover_rules=["Clear between scenes."],
            transition_rules=["Fade out previous."],
        ),
        visual_complexity=VisualComplexityPlan(
            data_structure="Array",
            estimated_element_budget=4,
            density_strategy="Representative small array.",
            motion_strategy="One step per beat.",
        ),
        feasibility_check=StoryboardFeasibilityCheck(feasible=True, issues=[], simplifications=[]),
        scenes=[
            ScenePlan(
                scene_index=1,
                teaching_stages_covered=[s.value for s in TeachingStageName if s != TeachingStageName.INTERMEDIATE_APPROACH],
                scene_title="Two Sum Overview",
                scene_goal="Trace two sum.",
                visual_elements=[
                    VisualElement(
                        element_id="arr_nums",
                        element_type="array_pointer",
                        zone="left_canvas",
                        content="[2,7,11,15]",
                        anchor_position="center",
                    )
                ],
                pointer_stacking_plan="Single pointer.",
                code_panel_title="Python Optimal",
                code_language="Python",
                code_lines=["return [0, 1]"],
                bottom_banner_text="Hash map gives O(N) time.",
                beats=[
                    AnimationBeat(
                        beat_index=1,
                        narration_segment="Start with the array.",
                        target_seconds=1.5,
                        algorithm_state_before="empty",
                        algorithm_state_after="loaded",
                        state_change="Display array.",
                        visual_action="Show arr_nums.",
                        active_code_lines=[1],
                        state_display="init",
                    ),
                    AnimationBeat(
                        beat_index=2,
                        narration_segment="Return the matching indices.",
                        target_seconds=1.5,
                        algorithm_state_before="loaded",
                        algorithm_state_after="done",
                        state_change="Highlight answer.",
                        visual_action="Confirm arr_nums.",
                        active_code_lines=[1],
                        state_display="done",
                    ),
                ],
                narration_script="Start with the array. Return the matching indices.",
                screen_cleanup="clear_board",
            )
        ],
    )


def test_langgraph_pipeline_retries_solver_on_tracer_failure_and_routes_qa_repair(monkeypatch, tmp_path):
    store = CheckpointStore(tmp_path / "run", "test_run", 1, "python")
    solve_calls = []
    qa_calls = []

    monkeypatch.setattr(lg, "fetch_problem", lambda n, language, save_dir=None: {
        "problem_number": n,
        "examples": [{"example_number": 1, "input": "nums = [2,7], target = 9", "output": "[0,1]"}],
    })

    def fake_solver(problem_text, language, verification_feedback="", previous_solution=None):
        solve_calls.append(bool(verification_feedback))
        # First attempt returns broken code; second attempt returns correct code!
        if len(solve_calls) == 1:
            code = "class Solution:\n    def twoSum(self, nums, target):\n        return [0, 0]\n"
        else:
            code = "class Solution:\n    def twoSum(self, nums, target):\n        return [0, 1]\n"
        return SolverOutput(
            approaches=[ApproachSolution(
                approach_tier="Optimal Solution", approach_name="Hash",
                code=code, time_complexity="O(N)", space_complexity="O(N)",
            )],
            edge_cases=[EdgeCase(Example_number=2, Input="nums = [3,6], target = 9", Output="[0,1]", Explanation="Simple.")],
        )

    monkeypatch.setattr(lg, "run_solver_agent", fake_solver)

    def fake_pedagogy(problem, solver, tracer_report=None, feedback=""):
        sections = [
            PedagogySection(
                stage=s,
                pedagogical_objective=f"Learn {s.value}",
                story_beats=[PedagogyBeatOutline(beat_label="B", key_point="P")],
            )
            for s in TeachingStageName if s != TeachingStageName.INTERMEDIATE_APPROACH
        ]
        return PedagogyPlanOutput(
            lesson_title="Two Sum",
            learning_arc_summary="Arc.",
            sections=sections,
            accuracy_check=TeachingAccuracyCheck(verified_facts=["Verified."], unsupported_claims=[], coverage_notes="Full."),
        )

    monkeypatch.setattr(lg, "run_pedagogy_agent", fake_pedagogy)
    monkeypatch.setattr(lg, "run_script_writer_agent", lambda ped, solver, feedback="": ScriptWriterOutput(
        scripts=[StageNarrationScript(stage=s.stage, spoken_script="Explain clearly.") for s in ped.sections]
    ))
    monkeypatch.setattr(lg, "run_storyboard_agent", lambda teaching, solver, tracer_report=None, feedback="": _minimal_storyboard())

    def fake_tts(sb, audio_dir, **kwargs):
        Path(audio_dir).mkdir(parents=True, exist_ok=True)
        ap = Path(audio_dir) / "scene_01.mp3"
        ap.write_bytes(b"a" * 700)
        return [{
            "scene_index": 1, "audio_path": str(ap), "duration_seconds": 2.0,
            "word_timestamps": [{"word": "Start", "start": 0.0, "end": 0.5}],
        }]

    monkeypatch.setattr(lg, "synthesize_scene_audio", fake_tts)
    monkeypatch.setattr(lg, "run_animator_agent", lambda *a, **kw: (
        "from manim import *\n"
        "class LeetCodeExplanation(Scene):\n"
        "    def construct(self):\n"
        "        self.clear(); self.scene_01(); self.clear()\n"
        "    def scene_01(self):\n"
        "        c = make_code_block('return [0, 1]', 'Python')\n"
        "        self.add(c)\n"
    ))
    monkeypatch.setattr(lg, "render_manim_video", lambda *a, **kw: (True, "ok"))
    monkeypatch.setattr(lg, "build_quality_report", lambda *a, **kw: {
        "required_checks_passed": True,
        "video_check": {"video_path": str(tmp_path / "final.mp4"), "frame_samples": []},
    })

    def fake_review(*a, **kw):
        qa_calls.append(1)
        if len(qa_calls) == 1:
            return AnimationReviewOutput(
                algorithm_correctness=9, pedagogical_quality=9, animation_quality=5,
                audio_quality=9, sync_quality=8,
                repair_tickets=[RepairTicket(
                    scene_index=1, severity="major", route_to="animator",
                    defect="Tight spacing.", expected="More padding.", acceptance_check="Clear gap.",
                )],
                approved=False,
            )
        return AnimationReviewOutput(
            algorithm_correctness=9, pedagogical_quality=9, animation_quality=9,
            audio_quality=9, sync_quality=9, approved=True,
        )

    monkeypatch.setattr(lg, "run_review_agent", fake_review)

    final_state = lg.run_langgraph_pipeline(store, {
        "run_id": "test_run",
        "run_dir": str(tmp_path / "run"),
        "problem_number": 1,
        "language": "python",
        "voice_provider": "gtts",
        "mux_mode": "manim_embedded",
        "max_retries": 3,
        "max_solver_retries": 2,
    })
    assert final_state["status"] == "completed"
    # Solver ran twice because deterministic tracer caught the broken [0, 0] output!
    assert solve_calls == [False, True]
    # QA critic rejected once and routed repair back before approving on attempt 2!
    assert len(qa_calls) == 2
