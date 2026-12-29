import json
from pathlib import Path

from backend.schemas.review_schema import AnimationReviewOutput, ReviewEvidence, ReviewIssue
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
from backend.schemas.teaching_schema import TeachingStageName
from backend.services import langgraph_pipeline as lg
from backend.services.checkpoints import CheckpointStore, sha256_text


def _two_scene_storyboard() -> dict:
    stages = [s.value for s in TeachingStageName if s != TeachingStageName.INTERMEDIATE_APPROACH]
    sb = StoryboardOutput(
        video_title="Cycle Detection",
        visual_theme=VisualTheme(data_structure_metaphor="Linked list."),
        visual_continuity=VisualContinuityPlan(
            persistent_elements=["ll"], layout_rules=["Keep zones separate."],
            state_carryover_rules=["Clear between scenes."], transition_rules=["Fade."],
        ),
        visual_complexity=VisualComplexityPlan(
            data_structure="LinkedList", estimated_element_budget=4,
            density_strategy="Small list.", motion_strategy="Step by step.",
        ),
        feasibility_check=StoryboardFeasibilityCheck(feasible=True, issues=[], simplifications=[]),
        scenes=[
            ScenePlan(
                scene_index=1, teaching_stages_covered=stages[:5],
                scene_title="Intro", scene_goal="Setup.",
                visual_elements=[VisualElement(element_id="ll_1", element_type="linked_list", zone="left_canvas", content="1->2", anchor_position="center")],
                pointer_stacking_plan="Stack.", code_panel_title="Python", code_language="Python",
                code_lines=["x = 1"], bottom_banner_text="Intro.",
                beats=[
                    AnimationBeat(beat_index=1, narration_segment="Show nodes.", target_seconds=1.0, algorithm_state_before="a", algorithm_state_after="b", state_change="Show", visual_action="Show ll_1.", active_code_lines=[1], state_display="init"),
                    AnimationBeat(beat_index=2, narration_segment="Move pointer.", target_seconds=1.0, algorithm_state_before="b", algorithm_state_after="c", state_change="Move", visual_action="Move ll_1.", active_code_lines=[1], state_display="step"),
                ],
                narration_script="Show nodes. Move pointer.", screen_cleanup="clear_board",
            ),
            ScenePlan(
                scene_index=2, teaching_stages_covered=stages[5:],
                scene_title="Detect", scene_goal="Find cycle.",
                visual_elements=[VisualElement(element_id="ll_2", element_type="linked_list", zone="left_canvas", content="1->2", anchor_position="center")],
                pointer_stacking_plan="Stack.", code_panel_title="Python", code_language="Python",
                code_lines=["x = 1"], bottom_banner_text="Cycle.",
                beats=[
                    AnimationBeat(beat_index=1, narration_segment="Check meet.", target_seconds=1.0, algorithm_state_before="c", algorithm_state_after="d", state_change="Check", visual_action="Highlight ll_2.", active_code_lines=[1], state_display="check"),
                    AnimationBeat(beat_index=2, narration_segment="Return node.", target_seconds=1.0, algorithm_state_before="d", algorithm_state_after="e", state_change="Done", visual_action="Confirm ll_2.", active_code_lines=[1], state_display="done"),
                ],
                narration_script="Check meet. Return node.", screen_cleanup="clear_board",
            ),
        ],
    )
    return sb.model_dump(mode="json")


def _seed_upstream_checkpoints(store: CheckpointStore, tmp_path: Path):
    store.save_json("problem", {"problem": {"problem_number": 142, "examples": []}}, "problem_fetched")
    store.save_json("solver", {"approaches": [], "edge_cases": []}, "solver_completed")
    store.save_json("teaching", {
        "sections": [],
        "accuracy_check": {"verified_facts": ["ok"], "unsupported_claims": [], "coverage_notes": "ok"},
    }, "teaching_completed")
    sb = _two_scene_storyboard()
    store.save_json("storyboard", sb, "storyboard_completed")
    audio_files = []
    for i in (1, 2):
        ap = tmp_path / f"scene_{i:02d}.mp3"
        ap.write_bytes(b"a" * 700)
        audio_files.append({
            "scene_index": i, "audio_path": str(ap), "duration_seconds": 2.0,
            "word_timestamps": [{"word": "Hi", "start": 0.0, "end": 0.5}],
        })
    store.save_json("audio_manifest", audio_files, "audio_synthesized")
    return audio_files


def test_resume_after_review_failure_skips_upstream_and_render(monkeypatch, tmp_path):
    run_dir = tmp_path / "run"
    store = CheckpointStore(run_dir, "r_review", 142, "python")
    _seed_upstream_checkpoints(store, tmp_path)

    code = (
        "from manim import *\n"
        "class LeetCodeExplanation(Scene):\n"
        "    def construct(self):\n"
        "        self.clear(); self.scene_01(); self.clear(); self.clear(); self.scene_02(); self.clear()\n"
        "    def scene_01(self):\n"
        "        self.add_sound('s1.mp3')\n"
        "        self.add(make_code_block('x = 1', 'Python'))\n"
        "    def scene_02(self):\n"
        "        self.add_sound('s2.mp3')\n"
        "        self.add(make_code_block('x = 1', 'Python'))\n"
    )
    video = tmp_path / "out.mp4"
    video.write_bytes(b"v" * 2048)
    store.save_text("animation_source", code, "animation_source_saved")
    store.save_json("quality_report", {
        "required_checks_passed": True,
        "render_passed": True,
        "video_check": {"video_path": str(video), "video_metadata_passed": True, "frame_samples": []},
    }, "quality_attempt_1")
    store.update_state(render_source_hash=sha256_text(code), status="failed", failed_stage="review")

    def forbidden(*a, **kw):
        raise AssertionError("Upstream/render stage must NOT run when resuming straight into review!")

    monkeypatch.setattr(lg, "run_solver_agent", forbidden)
    monkeypatch.setattr(lg, "run_teaching_agent", forbidden)
    monkeypatch.setattr(lg, "run_storyboard_agent", forbidden)
    monkeypatch.setattr(lg, "synthesize_scene_audio", forbidden)
    monkeypatch.setattr(lg, "run_animator_agent", forbidden)
    monkeypatch.setattr(lg, "render_manim_video", forbidden)
    monkeypatch.setattr(lg, "run_review_agent", lambda *a, **kw: AnimationReviewOutput(
        algorithm_correctness=9, pedagogical_quality=9, animation_quality=9,
        audio_quality=9, sync_quality=9, approved=True,
    ))

    final = lg.run_langgraph_pipeline(
        store, problem_number=142, language="python", voice_provider="gtts", max_retries=2
    )
    assert final["status"] == "completed"
    assert (run_dir / "langgraph_state.sqlite").exists()


def test_resume_after_review_rejection_repairs_only_flagged_scene(monkeypatch, tmp_path):
    run_dir = tmp_path / "run2"
    store = CheckpointStore(run_dir, "r_anim", 142, "python")
    audio_files = _seed_upstream_checkpoints(store, tmp_path)

    code = (
        "from manim import *\n"
        "class LeetCodeExplanation(Scene):\n"
        "    def construct(self):\n"
        "        self.clear(); self.scene_01(); self.clear(); self.clear(); self.scene_02(); self.clear()\n"
        "    def scene_01(self):\n"
        f"        self.add_sound({audio_files[0]['audio_path']!r})\n"
        "        self.add(make_code_block('x = 1', 'Python'))\n"
        "    def scene_02(self):\n"
        f"        self.add_sound({audio_files[1]['audio_path']!r})\n"
        "        self.add(make_code_block('x = 1', 'Python'))\n"
    )
    store.save_text("animation_source", code, "animation_source_saved")
    rejected = AnimationReviewOutput(
        algorithm_correctness=9, pedagogical_quality=9, animation_quality=5,
        audio_quality=9, sync_quality=8,
        issues=[ReviewIssue(
            severity="major", category="visual", scene_index=2,
            description="Overlap in scene 2.", fix_suggestion="Shift label up.",
            evidence=[ReviewEvidence(artifact="frame", location="scene 2", observed="Labels overlap.")],
        )],
        approved=False,
    )
    store.save_json("review", rejected.model_dump(mode="json"), "review_completed")
    store.update_state(status="failed", failed_stage="review", review_attempts=3)

    captured_targets = []

    def fake_animator(sb, am, feedback, prev, checkpoint_store=None, target_scenes=None):
        captured_targets.append(target_scenes)
        return code + "\n# fixed scene 2\n"

    video = tmp_path / "out2.mp4"
    video.write_bytes(b"v" * 2048)
    monkeypatch.setattr(lg, "run_animator_agent", fake_animator)
    monkeypatch.setattr(lg, "render_manim_video", lambda *a, **kw: (True, "ok"))
    monkeypatch.setattr(lg, "build_quality_report", lambda *a, **kw: {
        "required_checks_passed": True,
        "render_passed": True,
        "video_check": {"video_path": str(video), "video_metadata_passed": True, "frame_samples": []},
    })
    monkeypatch.setattr(lg, "run_review_agent", lambda *a, **kw: AnimationReviewOutput(
        algorithm_correctness=9, pedagogical_quality=9, animation_quality=9,
        audio_quality=9, sync_quality=9, approved=True,
    ))

    # Even though review_attempts was already 3, resuming with max_retries=2 gives fresh budget (3+2=5)!
    final = lg.run_langgraph_pipeline(
        store, problem_number=142, language="python", voice_provider="gtts", max_retries=2
    )
    assert final["status"] == "completed"
    assert captured_targets == [{2}]
    assert final["review_attempts"] == 4
