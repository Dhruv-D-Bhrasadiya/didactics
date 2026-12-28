import json
from types import SimpleNamespace

from backend.agents import animator_agent
from backend.schemas.animator_schema import SceneAnimationOutput
from backend.services.manim_runner import extract_failing_scene


def _make_scenes(indices=(1, 2)):
    return [
        SimpleNamespace(
            scene_index=index,
            code_lines=["x = 1"],
            model_dump_json=lambda indent=2, i=index: json.dumps({"scene_index": i}),
        )
        for index in indices
    ]


def test_animator_combines_plan_and_code_in_one_call_per_scene_external(monkeypatch, tmp_path):
    storyboard = SimpleNamespace(scenes=_make_scenes((1, 2)))
    audio = [
        {"scene_index": 1, "audio_path": "scene_01.mp3", "duration_seconds": 2.0},
        {"scene_index": 2, "audio_path": "scene_02.mp3", "duration_seconds": 2.0},
    ]
    calls = []

    def fake_invoke(prompt, schema, inputs, *, agent_name, temperature):
        calls.append(agent_name)
        index = json.loads(inputs["scene"])["scene_index"]
        return SceneAnimationOutput(
            scene_index=index,
            method_name=f"scene_{index:02d}",
            layout_notes="Separate title, visualization, and code zones.",
            component_choices=["make_code_block", "make_array"],
            animation_sequence=["Show the value."],
            audio_sync_notes="Use supplied word boundaries.",
            python_method=(
                f"def scene_{index:02d}(self):\n"
                "    code = make_code_block('x = 1', 'Python')\n"
                "    self.add(code)\n"
            ),
            used_components=["make_code_block"],
            preflight_notes=[],
        )

    monkeypatch.setattr(animator_agent, "invoke_structured", fake_invoke)
    source = animator_agent.run_animator_agent(storyboard, audio, mux_mode="external", max_workers=2)
    assert sorted(calls) == ["animator_scene_01", "animator_scene_02"]
    assert source.count("self.clear()") == 4
    assert "class LeetCodeExplanation(Scene)" in source

    methods = animator_agent._scene_method_map(source)
    wrappers = animator_agent.write_scene_wrappers(storyboard, methods, tmp_path / "wrappers")
    assert len(wrappers) == 2
    assert wrappers[1][0].exists() and wrappers[1][1] == "Scene01"


def test_animator_targeted_repair_only_regenerates_broken_scene(monkeypatch):
    storyboard = SimpleNamespace(scenes=_make_scenes((1, 2, 3)))
    audio = [{"scene_index": i, "audio_path": f"s{i}.mp3"} for i in (1, 2, 3)]
    prev_code = (
        "from manim import *\n"
        "class LeetCodeExplanation(Scene):\n"
        "    def construct(self):\n"
        "        pass\n"
        "    def scene_01(self):\n"
        "        c = make_code_block('x = 1', 'Python')\n"
        "        self.add(c)\n"
        "    def scene_02(self):\n"
        "        c = make_code_block('x = 1', 'Python')\n"
        "        self.add(c)\n"
        "    def scene_03(self):\n"
        "        c = make_code_block('x = 1', 'Python')\n"
        "        self.add(c)\n"
    )
    calls = []

    def fake_invoke(prompt, schema, inputs, *, agent_name, temperature):
        calls.append(agent_name)
        index = json.loads(inputs["scene"])["scene_index"]
        return SceneAnimationOutput(
            scene_index=index,
            method_name=f"scene_{index:02d}",
            layout_notes="Fixed scene 2.",
            component_choices=["make_code_block"],
            animation_sequence=["Fixed."],
            audio_sync_notes="Synced.",
            python_method=(
                f"def scene_{index:02d}(self):\n"
                "    c = make_code_block('x = 2', 'Python')\n"
                "    self.add(c)\n"
            ),
            used_components=["make_code_block"],
            preflight_notes=[],
        )

    monkeypatch.setattr(animator_agent, "invoke_structured", fake_invoke)
    source = animator_agent.run_animator_agent(
        storyboard,
        audio,
        error_feedback="Overlap detected in scene_02 at 00:04.",
        previous_code=prev_code,
        mux_mode="external",
    )
    assert calls == ["animator_scene_02"]
    assert "x = 2" in source
    assert "x = 1" in source


def test_animator_blocks_forbidden_imports():
    bad = "def scene_01(self):\n    import subprocess\n    c = make_code_block('x=1', 'Python')\n    self.add(c)\n"
    try:
        animator_agent._validate_method(bad, "scene_01", mux_mode="external")
        assert False, "Expected ValueError for forbidden import."
    except ValueError as exc:
        assert "forbidden import" in str(exc)


def test_extract_failing_scene_from_traceback():
    tb = 'Traceback:\n  File "solution_video.py", line 42, in scene_03\n    foo()'
    assert extract_failing_scene(tb) == 3
