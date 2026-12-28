import ast
import json
import re
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from langchain_core.prompts import ChatPromptTemplate

from backend.agents.llm_factory import invoke_structured
from backend.configs import ANIMATOR_MAX_WORKERS
from backend.schemas.animator_schema import SceneAnimationOutput
from backend.services.load_prompt import load_prompt
from backend.services.manim_catalog import format_catalog_for_prompt, get_component_names

_CHECKPOINT_LOCK = threading.Lock()
_FORBIDDEN_IMPORTS = {"os", "sys", "subprocess", "socket", "shutil", "ctypes", "urllib", "requests", "httpx"}

_COMPONENT_IMPORTS = (
    "BACKGROUND, PANEL_SURFACE, DATA_STRUCTURE, CURRENT, CONFIRMED, REJECTED, MUTED, "
    "fit_in_zone, safe_text, make_panel_box, make_title_bar, make_bottom_banner, make_state_tray, "
    "make_code_block, highlight_code_line, make_state_badge, make_data_node, make_pointer, "
    "stack_pointers, make_array, highlight_array_cell, make_linked_list, make_stack, make_queue, "
    "make_hash_map, make_hash_set, make_matrix, make_tree, make_graph, make_complexity_card, "
    "make_comparison_table, sync_wait_until"
)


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


def scene_class_name(index: int) -> str:
    return f"Scene{index:02d}"


def _validate_method(
    source: str,
    expected_name: str,
    require_code: bool = True,
    mux_mode: str = "external",
) -> None:
    tree = ast.parse(source)
    methods = [node for node in tree.body if isinstance(node, ast.FunctionDef)]
    if len(methods) != 1 or methods[0].name != expected_name:
        raise ValueError(f"Animator must return exactly one method named {expected_name}.")

    # Block unsafe imports inside generated scene methods.
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root = alias.name.split(".")[0]
                if root in _FORBIDDEN_IMPORTS:
                    raise ValueError(f"{expected_name} contains forbidden import '{root}'.")
        elif isinstance(node, ast.ImportFrom) and node.module:
            root = node.module.split(".")[0]
            if root in _FORBIDDEN_IMPORTS:
                raise ValueError(f"{expected_name} contains forbidden import '{root}'.")

    sound_calls = sum(
        1 for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
        and node.func.attr == "add_sound"
    )
    if mux_mode == "manim_embedded" and sound_calls != 1:
        raise ValueError(f"{expected_name} must attach exactly one scene audio file via self.add_sound.")
    if mux_mode == "external" and sound_calls > 0:
        raise ValueError(f"{expected_name} must NOT call self.add_sound when mux_mode='external'.")

    if require_code:
        code_calls = sum(
            1 for node in ast.walk(tree)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
            and node.func.id == "make_code_block"
        )
        if code_calls < 1:
            raise ValueError(f"{expected_name} must render its code excerpt with make_code_block(...).")


def _target_scenes(error_feedback: str, available: set[int], explicit_scenes: set[int] | None = None) -> set[int]:
    """Identify ONLY the scenes that actually need regeneration.

    Never blindly wipes all scenes unless feedback explicitly marks global failure
    with no scene indices attached.
    """
    if explicit_scenes is not None:
        return set(explicit_scenes) & available
    if not (error_feedback or "").strip():
        return set()

    found: set[int] = set()
    for pattern in (
        r'"scene_index"\s*:\s*(\d+)',
        r"\bscene[_ ]?(\d+)\b",
        r"\bScene(\d+)\b",
    ):
        found.update(int(match) for match in re.findall(pattern, error_feedback, re.IGNORECASE))
    found.intersection_update(available)
    if found:
        return found

    text = error_feedback.lower()
    if '"scene_index": null' in text and ('"severity": "critical"' in text or '"severity": "major"' in text):
        return set(available)
    return set()


def _shared_header() -> str:
    return (
        "from manim import *\n"
        f"from backend.services.manim_components import ({_COMPONENT_IMPORTS})\n\n"
    )


def write_scene_wrappers(
    storyboard,
    methods: dict[str, str],
    wrappers_dir: Path,
) -> dict[int, tuple[Path, str]]:
    """Write one standalone Manim Scene wrapper script per scene for isolated rendering/caching."""
    wrappers_dir = Path(wrappers_dir)
    wrappers_dir.mkdir(parents=True, exist_ok=True)
    header = _shared_header()
    mapping: dict[int, tuple[Path, str]] = {}
    for scene in storyboard.scenes:
        idx = scene.scene_index
        mname = _method_name(idx)
        cls_name = scene_class_name(idx)
        method_src = methods[mname]
        indented = "    " + method_src.replace("\n", "\n    ")
        body = (
            f"class {cls_name}(Scene):\n"
            f"    def construct(self):\n"
            f"        self.camera.background_color = BACKGROUND\n"
            f"        self.clear()\n"
            f"        self.{mname}()\n"
            f"        self.clear()\n\n"
            f"{indented}\n"
        )
        wrapper_path = wrappers_dir / f"scene_{idx:02d}_wrapper.py"
        wrapper_path.write_text(header + body, encoding="utf-8")
        mapping[idx] = (wrapper_path, cls_name)
    return mapping


def _generate_one_scene(
    *,
    prompt: ChatPromptTemplate,
    scene,
    audio: dict,
    method_name: str,
    error_feedback: str,
    existing_method: str,
    mux_mode: str,
    max_scene_retries: int = 2,
) -> SceneAnimationOutput:
    """Generate and validate a single scene with local retry so other scenes are untouched."""
    local_feedback = error_feedback
    prev = existing_method
    last_err: Exception | None = None
    for attempt in range(max_scene_retries + 1):
        result = invoke_structured(
            prompt,
            SceneAnimationOutput,
            {
                "scene": scene.model_dump_json(indent=2),
                "audio": json.dumps(audio, indent=2),
                "method_name": method_name,
                "feedback": local_feedback,
                "previous_method": prev,
            },
            agent_name=f"animator_{method_name}",
            temperature=0.1,
        )
        try:
            if result.scene_index != scene.scene_index or result.method_name != method_name:
                raise ValueError(
                    f"Mismatched scene identity: expected ({scene.scene_index}, {method_name}), "
                    f"got ({result.scene_index}, {result.method_name})."
                )
            _validate_method(
                result.python_method,
                method_name,
                require_code=bool(scene.code_lines),
                mux_mode=mux_mode,
            )
            return result
        except (SyntaxError, ValueError) as exc:
            last_err = exc
            prev = result.python_method
            local_feedback = (
                f"Attempt {attempt + 1} for {method_name} failed local validation: {exc}\n"
                "Fix ONLY this scene method and obey all visual/mux rules."
            )
    raise last_err or RuntimeError(f"Failed generating {method_name}.")


def assemble_full_source(storyboard, methods: dict[str, str]) -> str:
    scene_calls = []
    for scene in storyboard.scenes:
        name = _method_name(scene.scene_index)
        scene_calls.extend(["self.clear()", f"self.{name}()", "self.clear()"])
    construct_body = "\n        ".join(scene_calls)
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
    source = _shared_header() + class_body + method_body + "\n"
    ast.parse(source)
    return source


def run_animator_agent(
    storyboard,
    audio_manifest: list[dict],
    error_feedback: str = "",
    previous_code: str = "",
    checkpoint_store=None,
    *,
    mux_mode: str = "external",
    target_scenes: set[int] | None = None,
    max_workers: int | None = None,
) -> str:
    """Generate/repair scenes in parallel with strict per-scene isolation and checkpointing."""
    audio_by_scene = {item["scene_index"]: item for item in audio_manifest}
    saved = checkpoint_store.load_json("animator") if checkpoint_store else None
    saved = saved if isinstance(saved, dict) else {}
    methods = dict(saved.get("scene_methods", {}))
    outputs = dict(saved.get("scene_outputs", {}))
    for name, method in _scene_method_map(previous_code).items():
        methods.setdefault(name, method)

    scene_indexes = {scene.scene_index for scene in storyboard.scenes}
    repair_scenes = _target_scenes(error_feedback, scene_indexes, explicit_scenes=target_scenes)

    system_prompt = (
        load_prompt("animator_prompt.md")
        .replace("{component_catalog}", format_catalog_for_prompt())
        .replace("{mux_mode}", mux_mode)
    )
    prompt = ChatPromptTemplate.from_messages([
        ("system", system_prompt),
        (
            "human",
            "Create the complete plan and Python implementation in one response for this scene.\n"
            "Storyboard scene:\n{scene}\n\nAudio metadata and word alignment:\n{audio}\n\n"
            "Expected method name: {method_name}\n\nRepair feedback, if any:\n{feedback}\n\n"
            "Previous method, if repairing:\n{previous_method}",
        ),
    ])

    to_generate = []
    for position, scene in enumerate(storyboard.scenes, start=1):
        index = scene.scene_index
        name = _method_name(index)
        audio = audio_by_scene.get(index)
        if not audio:
            raise ValueError(f"Audio manifest is missing scene {index}.")
        existing_method = methods.get(name)
        valid_cached = False
        if existing_method and index not in repair_scenes:
            try:
                _validate_method(existing_method, name, require_code=bool(scene.code_lines), mux_mode=mux_mode)
                valid_cached = True
            except (SyntaxError, ValueError):
                valid_cached = False
        if valid_cached:
            print(f"[ANIMATOR] Scene {position}/{len(storyboard.scenes)}: restored checkpoint.", flush=True)
            continue
        to_generate.append((position, scene, audio, name, existing_method or ""))

    if to_generate:
        workers = max(1, min(max_workers or ANIMATOR_MAX_WORKERS, len(to_generate)))
        print(
            f"[ANIMATOR] Generating {len(to_generate)} scene(s) in parallel (workers={workers}, mux_mode={mux_mode}).",
            flush=True,
        )

        def _worker(item):
            position, scene, audio, name, existing_method = item
            if checkpoint_store:
                checkpoint_store.begin_stage(f"animator_{name}")
            result = _generate_one_scene(
                prompt=prompt,
                scene=scene,
                audio=audio,
                method_name=name,
                error_feedback=error_feedback,
                existing_method=existing_method,
                mux_mode=mux_mode,
            )
            return position, scene.scene_index, name, result

        if workers == 1:
            futures_results = [_worker(item) for item in to_generate]
            for position, index, name, result in futures_results:
                with _CHECKPOINT_LOCK:
                    methods[name] = result.python_method
                    outputs[str(index)] = result.model_dump(mode="json")
                    if checkpoint_store:
                        checkpoint_store.save_json(
                            "animator",
                            {
                                "scene_methods": methods,
                                "scene_outputs": outputs,
                                "completed_scene_indexes": sorted(int(k) for k in outputs),
                                "available_components": list(get_component_names()),
                                "mux_mode": mux_mode,
                            },
                            f"animator_{name}_completed",
                        )
                        state = checkpoint_store.state()
                        completed = sorted(set(state.get("animator_completed_scenes", [])) | {index})
                        checkpoint_store.update_state(animator_completed_scenes=completed)
                print(f"[ANIMATOR] Scene {position}/{len(storyboard.scenes)}: checkpoint saved.", flush=True)
        else:
            errors: list[tuple[int, Exception]] = []
            with ThreadPoolExecutor(max_workers=workers) as pool:
                future_map = {pool.submit(_worker, item): item for item in to_generate}
                for future in as_completed(future_map):
                    item = future_map[future]
                    scene_idx = item[1].scene_index
                    try:
                        position, index, name, result = future.result()
                    except Exception as exc:
                        errors.append((scene_idx, exc))
                        continue
                    with _CHECKPOINT_LOCK:
                        methods[name] = result.python_method
                        outputs[str(index)] = result.model_dump(mode="json")
                        if checkpoint_store:
                            checkpoint_store.save_json(
                                "animator",
                                {
                                    "scene_methods": methods,
                                    "scene_outputs": outputs,
                                    "completed_scene_indexes": sorted(int(k) for k in outputs),
                                    "available_components": list(get_component_names()),
                                    "mux_mode": mux_mode,
                                },
                                f"animator_{name}_completed",
                            )
                            state = checkpoint_store.state()
                            completed = sorted(set(state.get("animator_completed_scenes", [])) | {index})
                            checkpoint_store.update_state(animator_completed_scenes=completed)
                    print(f"[ANIMATOR] Scene {position}/{len(storyboard.scenes)}: checkpoint saved.", flush=True)
            if errors:
                summary = "; ".join(f"scene_{idx:02d}: {err}" for idx, err in sorted(errors))
                raise RuntimeError(f"Scene build failed for {len(errors)} scene(s) (others were checkpointed): {summary}")

    missing = [scene.scene_index for scene in storyboard.scenes if _method_name(scene.scene_index) not in methods]
    if missing:
        raise RuntimeError(f"Animator checkpoint is incomplete; missing scenes: {missing}")

    source = assemble_full_source(storyboard, methods)
    if checkpoint_store:
        checkpoint_store.save_json(
            "animator",
            {
                "scene_methods": methods,
                "scene_outputs": outputs,
                "completed_scene_indexes": sorted(int(k) for k in outputs),
                "available_components": list(get_component_names()),
                "mux_mode": mux_mode,
            },
            "animator_completed",
            advance_checkpoint=False,
        )
    return source
