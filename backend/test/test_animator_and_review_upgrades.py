import json
from types import SimpleNamespace
import pytest

from backend.agents import animator_agent, review_agent
from backend.schemas.animator_schema import SceneAnimationOutput
from backend.services.manim_runner import extract_failing_scene
from backend.services.quality_checks import analyze_frame_image


def test_animator_normalizes_wrong_add_sound_path_and_blocks_deprecated_apis():
    raw = (
        "def scene_01(self):\n"
        "    self.add_sound('wrong.mp3')\n"
        "    code = make_code_block('x = 1', 'Python')\n"
        "    self.add(code)\n"
    )
    fixed, changed = animator_agent._normalize_add_sound_path(raw, "/abs/scene_01.mp3")
    assert changed is True
    assert "'/abs/scene_01.mp3'" in fixed
    animator_agent._validate_method(fixed, "scene_01", expected_audio_path="/abs/scene_01.mp3")

    deprecated = (
        "def scene_01(self):\n"
        "    self.add_sound('/abs/scene_01.mp3')\n"
        "    self.play(ShowCreation(Circle()))\n"
    )
    with pytest.raises(ValueError, match="deprecated"):
        animator_agent._validate_method(deprecated, "scene_01", require_code=False)

    forbidden = (
        "def scene_01(self):\n"
        "    import subprocess\n"
        "    self.add_sound('/abs/scene_01.mp3')\n"
    )
    with pytest.raises(ValueError, match="forbidden import"):
        animator_agent._validate_method(forbidden, "scene_01", require_code=False)


def test_animator_targeted_repair_only_regenerates_flagged_scene(monkeypatch):
    scenes = [
        SimpleNamespace(
            scene_index=i,
            code_lines=["x = 1"],
            model_dump_json=lambda indent=None, idx=i: json.dumps({"scene_index": idx}),
        )
        for i in (1, 2, 3)
    ]
    storyboard = SimpleNamespace(scenes=scenes)
    audio = [
        {"scene_index": i, "audio_path": f"/a/scene_{i:02d}.mp3", "duration_seconds": 2.0, "word_timestamps": []}
        for i in (1, 2, 3)
    ]
    prev_code = (
        "from manim import *\n"
        "class LeetCodeExplanation(Scene):\n"
        "    def construct(self):\n"
        "        pass\n"
        "    def scene_01(self):\n"
        "        self.add_sound('/a/scene_01.mp3')\n"
        "        self.add(make_code_block('x = 1', 'Python'))\n"
        "    def scene_02(self):\n"
        "        self.add_sound('/a/scene_02.mp3')\n"
        "        self.add(make_code_block('x = 1', 'Python'))\n"
        "    def scene_03(self):\n"
        "        self.add_sound('/a/scene_03.mp3')\n"
        "        self.add(make_code_block('x = 1', 'Python'))\n"
    )
    calls = []

    def fake_invoke(prompt, schema, inputs, *, agent_name, temperature):
        calls.append(agent_name)
        idx = json.loads(inputs["scene"])["scene_index"]
        return SceneAnimationOutput(
            scene_index=idx,
            method_name=f"scene_{idx:02d}",
            layout_notes="Clean zone layout.",
            component_choices=["make_code_block"],
            animation_sequence=["Show code."],
            audio_sync_notes="Synced.",
            python_method=(
                f"def scene_{idx:02d}(self):\n"
                f"    self.add_sound('/a/scene_{idx:02d}.mp3')\n"
                "    self.add(make_code_block('x = 2', 'Python'))\n"
            ),
            used_components=["make_code_block"],
            preflight_notes=[],
        )

    monkeypatch.setattr(animator_agent, "invoke_structured", fake_invoke)
    out = animator_agent.run_animator_agent(
        storyboard, audio,
        error_feedback="Overlap in scene_02 at 3.2s.",
        previous_code=prev_code,
    )
    assert calls == ["animator_scene_02"]
    assert "x = 2" in out and "x = 1" in out


def test_review_uses_zero_llm_calls_on_syntax_or_render_failure(monkeypatch):
    def should_not_call(*a, **kw):
        raise AssertionError("LLM must NOT be called when syntax/render deterministically failed!")

    monkeypatch.setattr(review_agent, "invoke_structured", should_not_call)
    monkeypatch.setattr(review_agent, "invoke_structured_messages", should_not_call)

    code = (
        "class LeetCodeExplanation:\n"
        "    def scene_01(self):\n"
        "        pass\n"
        "    def scene_02(self):\n"
        "        bad_call()\n"
    )
    tb = 'Traceback (most recent call last):\n  File "solution_video.py", line 5, in scene_02\nNameError: bad_call'
    assert extract_failing_scene(tb, code) == 2

    res = review_agent.run_review_agent(
        storyboard=SimpleNamespace(model_dump_json=lambda: "{}"),
        audio_manifest=[],
        manim_code=code,
        render_log=tb,
        automated_checks={
            "syntax_passed": True,
            "render_passed": False,
            "audio_passed": True,
            "video_check": {"video_metadata_passed": False, "frame_samples": []},
        },
    )
    assert res.approved is False
    assert res.issues[0].scene_index == 2
    assert res.rendered_frames_reviewed == 0


def test_review_does_not_fallback_to_text_llm_on_quota_error(monkeypatch, tmp_path):
    frame = tmp_path / "f1.jpg"
    frame.write_bytes(b"fakejpeg" * 100)
    text_called = {"n": 0}

    def boom_vision(*a, **kw):
        raise RuntimeError("429 RESOURCE_EXHAUSTED quota exhausted")

    def fake_text(*a, **kw):
        text_called["n"] += 1
        raise AssertionError("Should not fall back to text LLM on quota error!")

    monkeypatch.setattr(review_agent, "invoke_structured_messages", boom_vision)
    monkeypatch.setattr(review_agent, "invoke_structured", fake_text)

    with pytest.raises(RuntimeError, match="quota"):
        review_agent.run_review_agent(
            storyboard=SimpleNamespace(model_dump_json=lambda: "{}"),
            audio_manifest=[],
            manim_code="",
            render_log="",
            automated_checks={
                "syntax_passed": True,
                "render_passed": True,
                "required_checks_passed": True,
                "video_check": {
                    "video_metadata_passed": True,
                    "frame_samples": [{"scene_index": 1, "timestamp_seconds": 1.0, "path": str(frame), "pixel_checks": {}}],
                },
            },
        )
    assert text_called["n"] == 0


def test_analyze_frame_detects_blank_image(tmp_path):
    from PIL import Image
    img = tmp_path / "blank.jpg"
    Image.new("RGB", (320, 180), (0, 0, 0)).save(img)
    rep = analyze_frame_image(img)
    assert rep["analyzed"] is True and rep["blank"] is True
