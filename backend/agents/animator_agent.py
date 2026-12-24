import ast
import json
import re
from langchain_core.prompts import ChatPromptTemplate

from backend.agents.llm_factory import invoke_structured
from backend.services.load_prompt import load_prompt
from backend.schemas.storyboard_schema import StoryboardOutput
from backend.schemas.animator_schema import SceneAnimationPlan, SceneCodeOutput


def _scene_method_map(source: str) -> dict[str, str]:
    if not source:
        return {}
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return {}
    return {node.name: ast.get_source_segment(source, node) or ""
            for node in ast.walk(tree) if isinstance(node, ast.FunctionDef) and node.name.startswith("scene_")}


def _method_name(index: int) -> str:
    return f"scene_{index:02d}"


def _validate_method(source: str, expected_name: str, require_code: bool = True) -> None:
    tree = ast.parse(source)
    methods = [node for node in tree.body if isinstance(node, ast.FunctionDef)]
    if len(methods) != 1 or methods[0].name != expected_name:
        raise ValueError(f"Animator must return exactly one method named {expected_name}.")
    add_sound_calls = sum(1 for node in ast.walk(tree)
                          if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                          and node.func.attr == "add_sound")
    if add_sound_calls != 1:
        raise ValueError(f"{expected_name} must attach exactly one scene audio file with self.add_sound(...).")
    if require_code:
        code_calls = sum(1 for node in ast.walk(tree)
                         if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                         and node.func.id == "make_code_block")
        if code_calls < 1:
            raise ValueError(f"{expected_name} must render its code excerpt with make_code_block(...).")


def _target_scene(error_feedback: str, available: set[int]) -> int | None:
    patterns = (r'"scene_index"\s*:\s*(\d+)', r"scene[_ ]?(\d+)", r"scene\s+(\d+)")
    for pattern in patterns:
        match = re.search(pattern, error_feedback or "", re.IGNORECASE)
        if match:
            value = int(match.group(1))
            if value in available:
                return value
    return min(available) if available else None


def run_animator_agent(storyboard: StoryboardOutput, audio_manifest: list[dict],
                       error_feedback: str = "", previous_code: str = "") -> str:
    """Plan and implement each scene independently; preserve unaffected methods during repair."""
    audio_by_scene = {item["scene_index"]: item for item in audio_manifest}
    previous_methods = _scene_method_map(previous_code)
    scene_indexes = {scene.scene_index for scene in storyboard.scenes}
    failed_scene = _target_scene(error_feedback, scene_indexes) if error_feedback else None
    generated_methods = []

    for scene in storyboard.scenes:
        index, name = scene.scene_index, _method_name(scene.scene_index)
        if error_feedback and previous_methods and index != failed_scene and name in previous_methods:
            method = previous_methods[name]
            _validate_method(method, name, require_code=bool(scene.code_lines))
            generated_methods.append(method)
            continue
        audio = audio_by_scene.get(index)
        if not audio:
            raise ValueError(f"Audio manifest is missing scene {index}.")
        plan_prompt = ChatPromptTemplate.from_messages([
            ("system", "Plan implementation for exactly one Manim scene. Specify layout, reusable components, state transitions, and word-timestamp synchronization. Return SceneAnimationPlan."),
            ("human", "Storyboard scene:\n{scene}\nAudio metadata and word alignment:\n{audio}\nExpected method name: {method_name}"),
        ])
        plan = invoke_structured(plan_prompt, SceneAnimationPlan,
            {"scene": scene.model_dump_json(indent=2), "audio": json.dumps(audio, indent=2), "method_name": name},
            agent_name=f"animator_planner_scene_{index}", temperature=0.1)
        if plan.scene_index != index or plan.method_name != name:
            raise ValueError(f"Animator planner returned mismatched scene identity for scene {index}.")

        code_prompt = ChatPromptTemplate.from_messages([
            ("system", load_prompt("animator_prompt.md")),
            ("human", "Storyboard scene:\n{scene}\n\nAnimation plan:\n{plan}\n\nAudio entry:\n{audio}\n\nRepair feedback:\n{feedback}\n\nPrevious method (if repairing):\n{previous_method}"),
        ])
        result = invoke_structured(code_prompt, SceneCodeOutput, {
            "scene": scene.model_dump_json(indent=2), "plan": plan.model_dump_json(indent=2),
            "audio": json.dumps(audio, indent=2), "feedback": error_feedback,
            "previous_method": previous_methods.get(name, ""),
        }, agent_name=f"animator_codegen_scene_{index}", temperature=0.1)
        if result.scene_index != index or result.method_name != name:
            raise ValueError(f"Animator codegen returned mismatched scene identity for scene {index}.")
        _validate_method(result.python_method, name, require_code=bool(scene.code_lines))
        generated_methods.append(result.python_method)

    calls = "\n        ".join(f"self.{_method_name(scene.scene_index)}()" for scene in storyboard.scenes)
    imports = ("from manim import *\n"
               "from backend.assets.manim_components import (make_code_block, make_state_badge, "
               "make_data_node, make_pointer, BACKGROUND, DATA_STRUCTURE, CURRENT, CONFIRMED, REJECTED)\n\n")
    class_body = ("class LeetCodeExplanation(Scene):\n"
                  "    def construct(self):\n"
                  "        self.camera.background_color = BACKGROUND\n        " + calls + "\n\n")
    methods = "\n\n".join("    " + method.replace("\n", "\n    ") for method in generated_methods)
    source = imports + class_body + methods + "\n"
    ast.parse(source)
    return source
