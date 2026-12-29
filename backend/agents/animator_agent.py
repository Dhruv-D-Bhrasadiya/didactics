import ast
import json
import re
from langchain_core.prompts import ChatPromptTemplate

from backend.agents.llm_factory import invoke_structured
from backend.services.load_prompt import load_prompt
from backend.schemas.animator_schema import SceneAnimationOutput


def _scene_method_map(source: str) -> dict[str, str]:
    if not source:
        return {}
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return {}
    return {
        node.name: ast.get_source_segment(source, node) or ""
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef) and node.name.startswith("scene_")
    }


def _method_name(index: int) -> str:
    return f"scene_{index:02d}"


def _validate_method(source: str, expected_name: str, require_code: bool = True) -> None:
    tree = ast.parse(source)
    methods = [node for node in tree.body if isinstance(node, ast.FunctionDef)]
    if len(methods) != 1 or methods[0].name != expected_name:
        raise ValueError(f"Animator must return exactly one method named {expected_name}.")
    sound_calls = sum(
        1 for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
        and node.func.attr == "add_sound"
    )
    if sound_calls != 1:
        raise ValueError(f"{expected_name} must attach exactly one scene audio file.")
    if require_code:
        code_calls = sum(
            1 for node in ast.walk(tree)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
            and node.func.id == "make_code_block"
        )
        if code_calls < 1:
            raise ValueError(f"{expected_name} must render its code excerpt with make_code_block(...).")


def _target_scenes(error_feedback: str, available: set[int]) -> set[int]:
    found = set()
    for pattern in (r'"scene_index"\s*:\s*(\d+)', r"scene[_ ]?(\d+)", r"scene\s+(\d+)"):
        found.update(int(match) for match in re.findall(pattern, error_feedback or "", re.IGNORECASE))
    found.intersection_update(available)
    if found:
        return found
    text = (error_feedback or "").lower()
    if any(marker in text for marker in (
        "syntax", "render failed", "overlap", "collision", "clipping", "clipped", "layout"
    )):
        return set(available)
    if '"scene_index": null' in text and ('"severity": "critical"' in text or '"severity": "major"' in text):
        return set(available)
    return set()


def run_animator_agent(
    storyboard,
    audio_manifest: list[dict],
    error_feedback: str = "",
    previous_code: str = "",
    checkpoint_store=None,
) -> str:
    """Generate one combined plan+implementation response per scene and checkpoint each scene."""
    audio_by_scene = {item["scene_index"]: item for item in audio_manifest}
    saved = checkpoint_store.load_json("animator") if checkpoint_store else None
    saved = saved if isinstance(saved, dict) else {}
    methods = dict(saved.get("scene_methods", {}))
    outputs = dict(saved.get("scene_outputs", {}))
    for name, method in _scene_method_map(previous_code).items():
        methods.setdefault(name, method)

    scene_indexes = {scene.scene_index for scene in storyboard.scenes}
    repair_scenes = _target_scenes(error_feedback, scene_indexes)
    prompt = ChatPromptTemplate.from_messages([
        ("system", load_prompt("animator_prompt.md")),
        ("human",
         "Create the complete plan and Python implementation in one response for this scene.\n"
         "Storyboard scene:\n{scene}\n\nAudio metadata and word alignment:\n{audio}\n\n"
         "Expected method name: {method_name}\n\nRepair feedback, if any:\n{feedback}\n\n"
         "Previous method, if repairing:\n{previous_method}"),
    ])

    for position, scene in enumerate(storyboard.scenes, start=1):
        index = scene.scene_index
        name = _method_name(index)
        audio = audio_by_scene.get(index)
        if not audio:
            raise ValueError(f"Audio manifest is missing scene {index}.")

        existing_method = methods.get(name)
        must_regenerate = index in repair_scenes or not existing_method
        if not must_regenerate:
            _validate_method(existing_method, name, require_code=bool(scene.code_lines))
            print(f"[ANIMATOR] Scene {position}/{len(storyboard.scenes)}: restored checkpoint.", flush=True)
            continue

        print(f"[ANIMATOR] Scene {position}/{len(storyboard.scenes)}: generating combined plan and code (one LLM call).", flush=True)
        if checkpoint_store:
            checkpoint_store.begin_stage(f"animator_scene_{index:02d}")
        result = invoke_structured(
            prompt, SceneAnimationOutput,
            {
                "scene": scene.model_dump_json(indent=2),
                "audio": json.dumps(audio, indent=2),
                "method_name": name,
                "feedback": error_feedback,
                "previous_method": existing_method or "",
            },
            agent_name=f"animator_scene_{index:02d}",
            temperature=0.1,
        )
        if result.scene_index != index or result.method_name != name:
            raise ValueError(f"Animator returned mismatched scene identity for scene {index}.")
        _validate_method(result.python_method, name, require_code=bool(scene.code_lines))
        methods[name] = result.python_method
        outputs[str(index)] = result.model_dump(mode="json")

        if checkpoint_store:
            checkpoint_store.save_json(
                "animator",
                {"scene_methods": methods, "scene_outputs": outputs,
                 "completed_scene_indexes": sorted(int(key) for key in outputs)},
                f"animator_scene_{index:02d}_completed",
            )
            state = checkpoint_store.state()
            completed = sorted(set(state.get("animator_completed_scenes", [])) | {index})
            checkpoint_store.update_state(animator_completed_scenes=completed)
        print(f"[ANIMATOR] Scene {position}/{len(storyboard.scenes)}: method checkpoint saved.", flush=True)

    missing = [scene.scene_index for scene in storyboard.scenes if _method_name(scene.scene_index) not in methods]
    if missing:
        raise RuntimeError(f"Animator checkpoint is incomplete; missing scenes: {missing}")

    scene_calls = []
    for scene in storyboard.scenes:
        name = _method_name(scene.scene_index)
        scene_calls.extend(["self.clear()", f"self.{name}()", "self.clear()"])
    construct_body = "\n        ".join(scene_calls)
    imports = (
        "from manim import *\n"
        "from backend.services.manim_components import (make_code_block, make_state_badge, "
        "make_data_node, make_pointer, BACKGROUND, DATA_STRUCTURE, CURRENT, CONFIRMED, REJECTED)\n\n"
    )
    class_body = (
        "class LeetCodeExplanation(Scene):\n"
        "    def construct(self):\n"
        "        self.camera.background_color = BACKGROUND\n"
        f"        {construct_body}\n\n"
    )
    method_body = "\n\n".join(
        "    " + methods[_method_name(scene.scene_index)].replace("\n", "\n    ")
        for scene in storyboard.scenes
    )
    source = imports + class_body + method_body + "\n"
    ast.parse(source)
    if checkpoint_store:
        checkpoint_store.save_json(
            "animator",
            {"scene_methods": methods, "scene_outputs": outputs,
             "completed_scene_indexes": sorted(int(key) for key in outputs)},
            "animator_completed", advance_checkpoint=False,
        )
    return source
