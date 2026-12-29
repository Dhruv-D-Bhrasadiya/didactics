import ast
import hashlib
import json
import re
from langchain_core.prompts import ChatPromptTemplate

from backend.agents.llm_factory import invoke_structured
from backend.services.load_prompt import load_prompt
from backend.schemas.animator_schema import SceneAnimationOutput

_FORBIDDEN_IMPORTS = {"os", "sys", "subprocess", "shutil", "socket", "ctypes", "urllib", "requests", "httpx"}
_DEPRECATED_APIS = {
    "ShowCreation": "Create",
    "TextMobject": "Text",
    "TexMobject": "MathTex",
    "FadeInFrom": "FadeIn",
    "FadeOutAndShift": "FadeOut",
    "GraphScene": "Scene",
}
_HELPER_IMPORTS = (
    "BACKGROUND, PANEL_SURFACE, DATA_STRUCTURE, CURRENT, CONFIRMED, REJECTED, MUTED, "
    "fit_in_zone, safe_text, make_code_block, highlight_code_line, make_state_badge, "
    "make_title_bar, make_bottom_banner, make_data_node, make_pointer, stack_pointers, "
    "make_array, make_linked_list, make_hash_map, sync_wait_until"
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


def _scene_input_hash(scene, audio: dict) -> str:
    payload = {
        "scene": scene.model_dump_json() if hasattr(scene, "model_dump_json") else str(scene),
        "audio_path": str(audio.get("audio_path", "")),
        "duration_seconds": round(float(audio.get("duration_seconds", 0.0) or 0.0), 3),
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()[:16]


def _compact_audio_summary(audio: dict, max_milestones: int = 24) -> dict:
    """Summarize word timestamps cleanly to save tokens while preserving exact sync timing."""
    words = audio.get("word_timestamps") or []
    milestones: list[dict] = []
    if len(words) <= max_milestones:
        milestones = words
    elif words:
        step = (len(words) - 1) / max(1, max_milestones - 1)
        seen = set()
        for i in range(max_milestones):
            idx = min(len(words) - 1, int(round(i * step)))
            if idx not in seen:
                seen.add(idx)
                milestones.append(words[idx])
    return {
        "scene_index": audio.get("scene_index"),
        "audio_path": audio.get("audio_path"),
        "duration_seconds": audio.get("duration_seconds"),
        "alignment_method": audio.get("alignment_method"),
        "word_count": len(words),
        "timing_milestones": milestones,
    }


def _normalize_add_sound_path(source: str, expected_audio_path: str) -> tuple[str, bool]:
    """If the method has exactly one add_sound('wrong_path'), rewrite the literal safely."""
    if not expected_audio_path:
        return source, False
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return source, False
    sound_calls = [
        node for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "add_sound"
    ]
    if len(sound_calls) != 1 or not sound_calls[0].args:
        return source, False
    arg0 = sound_calls[0].args[0]
    if not isinstance(arg0, ast.Constant) or not isinstance(arg0.value, str):
        return source, False
    if arg0.value == expected_audio_path:
        return source, False
    old_seg = ast.get_source_segment(source, arg0)
    if not old_seg:
        return source, False
    updated = source.replace(old_seg, repr(expected_audio_path), 1)
    try:
        ast.parse(updated)
        return updated, True
    except SyntaxError:
        return source, False


def _validate_method(
    source: str,
    expected_name: str,
    require_code: bool = True,
    expected_audio_path: str = "",
) -> None:
    tree = ast.parse(source)
    methods = [node for node in tree.body if isinstance(node, ast.FunctionDef)]
    if len(methods) != 1 or methods[0].name != expected_name:
        raise ValueError(f"Animator must return exactly one method named {expected_name}.")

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
        elif isinstance(node, ast.Name) and node.id in _DEPRECATED_APIS:
            raise ValueError(
                f"{expected_name} uses deprecated Manim API '{node.id}'; use '{_DEPRECATED_APIS[node.id]}'."
            )
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "Code":
            raise ValueError(f"{expected_name} must use make_code_block(...) instead of Manim Code(...).")

    sound_calls = [
        node for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
        and node.func.attr == "add_sound"
    ]
    if len(sound_calls) != 1:
        raise ValueError(f"{expected_name} must attach exactly one scene audio file via self.add_sound.")
    if expected_audio_path and sound_calls[0].args:
        arg0 = sound_calls[0].args[0]
        if isinstance(arg0, ast.Constant) and isinstance(arg0.value, str) and arg0.value != expected_audio_path:
            raise ValueError(
                f"{expected_name} add_sound path mismatch: expected {expected_audio_path!r}, got {arg0.value!r}."
            )

    if require_code:
        code_calls = sum(
            1 for node in ast.walk(tree)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
            and node.func.id == "make_code_block"
        )
        if code_calls < 1:
            raise ValueError(f"{expected_name} must render its code excerpt with make_code_block(...).")


def _target_scenes(error_feedback: str, available: set[int], explicit_scenes: set[int] | None = None) -> set[int]:
    """Select ONLY affected scenes; never blindly wipe all scenes on localized errors."""
    if explicit_scenes is not None:
        return set(explicit_scenes) & available
    if not (error_feedback or "").strip():
        return set()

    found: set[int] = set()
    for pattern in (r'"scene_index"\s*:\s*(\d+)', r"\bscene[_ ]?(\d+)\b", r"\bscene\s+(\d+)\b"):
        found.update(int(match) for match in re.findall(pattern, error_feedback, re.IGNORECASE))
    found.intersection_update(available)
    if found:
        return found

    text = error_feedback.lower()
    if '"scene_index": null' in text and ('"severity": "critical"' in text or '"severity": "major"' in text):
        return set(available)
    return set()


def _compact_scene_feedback(error_feedback: str, scene_index: int) -> str:
    """Trim feedback to relevant context for this scene instead of re-sending huge JSON blobs."""
    raw = (error_feedback or "").strip()
    if not raw:
        return ""
    if len(raw) <= 1800:
        return raw
    # Try extracting only issues matching this scene_index or global issues.
    try:
        json_start = raw.find("{")
        if json_start != -1:
            parsed = json.loads(raw[json_start:])
            relevant = [
                iss for iss in parsed.get("issues") or []
                if iss.get("scene_index") in (None, scene_index)
                and iss.get("severity") in {"critical", "major"}
            ]
            crit = parsed.get("critical_failures") or []
            if relevant or crit:
                return json.dumps(
                    {"critical_failures": crit, "issues": relevant},
                    ensure_ascii=False,
                )
    except (ValueError, TypeError):
        pass
    return raw[:1800]


def assemble_full_source(storyboard, methods: dict[str, str]) -> str:
    scene_calls = []
    for scene in storyboard.scenes:
        name = _method_name(scene.scene_index)
        scene_calls.extend(["self.clear()", f"self.{name}()", "self.clear()"])
    construct_body = "\n        ".join(scene_calls)
    imports = (
        "from manim import *\n"
        f"from backend.services.manim_components import ({_HELPER_IMPORTS})\n\n"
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
    return source


def run_animator_agent(
    storyboard,
    audio_manifest: list[dict],
    error_feedback: str = "",
    previous_code: str = "",
    checkpoint_store=None,
    *,
    target_scenes: set[int] | None = None,
    max_scene_retries: int = 1,
) -> str:
    """Generate one combined plan+implementation per scene with strict validation, caching, and targeted repair."""
    audio_by_scene = {item["scene_index"]: item for item in audio_manifest}
    saved = checkpoint_store.load_json("animator") if checkpoint_store else None
    saved = saved if isinstance(saved, dict) else {}
    methods = dict(saved.get("scene_methods", {}))
    outputs = dict(saved.get("scene_outputs", {}))
    scene_hashes = dict(saved.get("scene_hashes", {}))
    for name, method in _scene_method_map(previous_code).items():
        methods.setdefault(name, method)

    scene_indexes = {scene.scene_index for scene in storyboard.scenes}
    repair_scenes = _target_scenes(error_feedback, scene_indexes, explicit_scenes=target_scenes)

    prompt = ChatPromptTemplate.from_messages([
        ("system", load_prompt("animator_prompt.md")),
        (
            "human",
            "Create the complete plan and Python implementation in one response for this scene.\n"
            "Storyboard scene:\n{scene}\n\nAudio summary:\n{audio}\n\n"
            "Expected method name: {method_name}\n\nRepair feedback, if any:\n{feedback}\n\n"
            "Previous method, if repairing:\n{previous_method}",
        ),
    ])

    for position, scene in enumerate(storyboard.scenes, start=1):
        index = scene.scene_index
        name = _method_name(index)
        audio = audio_by_scene.get(index)
        if not audio:
            raise ValueError(f"Audio manifest is missing scene {index}.")
        expected_audio_path = str(audio.get("audio_path", ""))
        input_hash = _scene_input_hash(scene, audio)

        existing_method = methods.get(name)
        valid_cached = False
        if existing_method and index not in repair_scenes:
            hash_ok = (str(index) not in scene_hashes) or (scene_hashes.get(str(index)) == input_hash)
            if hash_ok:
                normalized_existing, was_fixed = _normalize_add_sound_path(existing_method, expected_audio_path)
                try:
                    _validate_method(
                        normalized_existing,
                        name,
                        require_code=bool(scene.code_lines),
                        expected_audio_path=expected_audio_path,
                    )
                    if was_fixed:
                        methods[name] = normalized_existing
                    valid_cached = True
                except (SyntaxError, ValueError):
                    valid_cached = False

        if valid_cached:
            print(f"[ANIMATOR] Scene {position}/{len(storyboard.scenes)}: restored checkpoint.", flush=True)
            continue

        print(f"[ANIMATOR] Scene {position}/{len(storyboard.scenes)}: generating combined plan and code.", flush=True)
        if checkpoint_store:
            checkpoint_store.begin_stage(f"animator_scene_{index:02d}")

        scene_json = scene.model_dump_json() if hasattr(scene, "model_dump_json") else json.dumps({"scene_index": index})
        audio_summary_json = json.dumps(_compact_audio_summary(audio))
        local_feedback = _compact_scene_feedback(error_feedback, index)
        prev_method = existing_method or ""

        result = None
        last_err: Exception | None = None
        for attempt in range(max_scene_retries + 1):
            candidate = invoke_structured(
                prompt,
                SceneAnimationOutput,
                {
                    "scene": scene_json,
                    "audio": audio_summary_json,
                    "method_name": name,
                    "feedback": local_feedback,
                    "previous_method": prev_method,
                },
                agent_name=f"animator_scene_{index:02d}",
                temperature=0.1,
            )
            fixed_method, path_fixed = _normalize_add_sound_path(candidate.python_method, expected_audio_path)
            if path_fixed:
                candidate = candidate.model_copy(update={
                    "python_method": fixed_method,
                    "preflight_notes": [*candidate.preflight_notes, "Auto-bound exact audio_path in add_sound."],
                })
            try:
                if candidate.scene_index != index or candidate.method_name != name:
                    raise ValueError(f"Mismatched scene identity for scene {index}: got ({candidate.scene_index}, {candidate.method_name}).")
                _validate_method(
                    candidate.python_method,
                    name,
                    require_code=bool(scene.code_lines),
                    expected_audio_path=expected_audio_path,
                )
                result = candidate
                break
            except (SyntaxError, ValueError) as exc:
                last_err = exc
                prev_method = candidate.python_method
                local_feedback = (
                    f"Validation failed (attempt {attempt + 1}): {exc}\n"
                    f"Fix ONLY {name}; ensure exact audio_path={expected_audio_path!r} and valid Manim CE APIs."
                )

        if result is None:
            raise last_err or RuntimeError(f"Animator failed validation for scene {index}.")

        methods[name] = result.python_method
        outputs[str(index)] = result.model_dump(mode="json")
        scene_hashes[str(index)] = input_hash

        if checkpoint_store:
            checkpoint_store.save_json(
                "animator",
                {
                    "scene_methods": methods,
                    "scene_outputs": outputs,
                    "scene_hashes": scene_hashes,
                    "completed_scene_indexes": sorted(int(key) for key in outputs),
                },
                f"animator_scene_{index:02d}_completed",
            )
            state = checkpoint_store.state()
            completed = sorted(set(state.get("animator_completed_scenes", [])) | {index})
            checkpoint_store.update_state(animator_completed_scenes=completed)
        print(f"[ANIMATOR] Scene {position}/{len(storyboard.scenes)}: method checkpoint saved.", flush=True)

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
                "scene_hashes": scene_hashes,
                "completed_scene_indexes": sorted(int(key) for key in outputs),
            },
            "animator_completed",
            advance_checkpoint=False,
        )
    return source
