import json
from types import SimpleNamespace

from backend.agents import animator_agent
from backend.schemas.animator_schema import SceneAnimationOutput


def test_animator_combines_plan_and_code_in_one_call_per_scene(monkeypatch):
    scenes = [
        SimpleNamespace(
            scene_index=index,
            code_lines=["x = 1"],
            model_dump_json=lambda indent=2, i=index: json.dumps({"scene_index": i}),
        )
        for index in (1, 2)
    ]
    storyboard = SimpleNamespace(scenes=scenes)
    audio = [
        {"scene_index": 1, "audio_path": "scene_01.mp3"},
        {"scene_index": 2, "audio_path": "scene_02.mp3"},
    ]
    calls = []

    def fake_invoke(prompt, schema, inputs, *, agent_name, temperature):
        calls.append(agent_name)
        index = json.loads(inputs["scene"])["scene_index"]
        return SceneAnimationOutput(
            scene_index=index,
            method_name=f"scene_{index:02d}",
            layout_notes="Separate title, visualization, and code zones.",
            component_choices=["make_code_block"],
            animation_sequence=["Show the value."],
            audio_sync_notes="Use supplied word boundaries.",
            python_method=(
                f"def scene_{index:02d}(self):\n"
                "    self.add_sound('scene.mp3')\n"
                "    code = make_code_block('x = 1', 'Python')\n"
                "    self.add(code)\n"
            ),
            used_components=["make_code_block"],
            preflight_notes=[],
        )

    monkeypatch.setattr(animator_agent, "invoke_structured", fake_invoke)
    source = animator_agent.run_animator_agent(storyboard, audio)
    assert calls == ["animator_scene_01", "animator_scene_02"]
    assert source.count("self.clear()") == 4
    assert "class LeetCodeExplanation(Scene)" in source
