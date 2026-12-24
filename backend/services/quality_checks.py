import ast
import json
import shutil
import subprocess
from pathlib import Path


def validate_audio_manifest(manifest: list[dict], expected_scene_count: int) -> dict:
    issues = []
    if len(manifest) != expected_scene_count:
        issues.append(f"Expected {expected_scene_count} scene audio files, found {len(manifest)}.")
    for item in manifest:
        path = Path(item.get("audio_path", ""))
        if not path.exists() or path.stat().st_size < 512:
            issues.append(f"Scene {item.get('scene_index')} audio file is missing or empty.")
        timestamps = item.get("word_timestamps") or []
        previous_end = -1.0
        for word in timestamps:
            start, end = float(word.get("start", -1)), float(word.get("end", -1))
            if start < previous_end or end < start:
                issues.append(f"Scene {item.get('scene_index')} has non-monotonic word timestamps.")
                break
            previous_end = end
        if not timestamps:
            issues.append(f"Scene {item.get('scene_index')} has no word-level timing data.")
    return {"audio_passed": not issues, "issues": issues}


def validate_animation_source(source: str, expected_scene_count: int) -> dict:
    issues = []
    try:
        tree = ast.parse(source)
    except SyntaxError as exc:
        return {"source_passed": False, "issues": [f"AST parse failed: {exc}"]}
    scene_methods = [node for node in ast.walk(tree)
                     if isinstance(node, ast.FunctionDef) and node.name.startswith("scene_")]
    methods = {node.name for node in scene_methods}
    missing = [f"scene_{index:02d}" for index in range(1, expected_scene_count + 1)
               if f"scene_{index:02d}" not in methods]
    if missing:
        issues.append("Missing generated scene methods: " + ", ".join(missing))
    add_sound_calls = sum(1 for node in ast.walk(tree)
                          if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                          and node.func.attr == "add_sound")
    if add_sound_calls < expected_scene_count:
        issues.append(f"Expected at least {expected_scene_count} scene audio calls, found {add_sound_calls}.")
    code_block_calls = sum(1 for node in ast.walk(tree)
                           if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                           and node.func.id == "make_code_block")
    if code_block_calls == 0:
        issues.append("Scene methods must render code with make_code_block from manim-code-blocks-redux.")
    return {"source_passed": not issues, "issues": issues}


def inspect_rendered_video(script_path: Path, media_dir: Path) -> dict:
    candidates = [path for path in Path(media_dir).rglob("*.mp4") if script_path.stem in str(path)]
    if not candidates:
        return {"video_metadata_passed": False, "issues": ["No rendered MP4 found under the Manim media directory."]}
    video = max(candidates, key=lambda path: path.stat().st_mtime)
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        return {"video_metadata_passed": True, "video_path": str(video), "issues": [],
                "metadata_note": "ffprobe unavailable; file existence checked only."}
    proc = subprocess.run([ffprobe, "-v", "error", "-show_entries",
                           "format=duration:stream=codec_type,width,height,r_frame_rate",
                           "-of", "json", str(video)], capture_output=True, text=True)
    if proc.returncode:
        return {"video_metadata_passed": False, "video_path": str(video), "issues": [proc.stderr[-1000:]]}
    metadata = json.loads(proc.stdout)
    streams = metadata.get("streams", [])
    video_streams = [item for item in streams if item.get("codec_type") == "video"]
    duration = float(metadata.get("format", {}).get("duration", 0))
    issues = []
    if not video_streams:
        issues.append("Rendered file has no video stream.")
    if duration <= 0:
        issues.append("Rendered video duration is invalid.")
    if video_streams and (not video_streams[0].get("width") or not video_streams[0].get("height")):
        issues.append("Rendered video dimensions are invalid.")
    return {"video_metadata_passed": not issues, "video_path": str(video),
            "duration_seconds": duration, "streams": streams, "issues": issues}


def build_quality_report(source: str, script_path: Path, media_dir: Path,
                         audio_manifest: list[dict], scene_count: int,
                         syntax_passed: bool, render_passed: bool) -> dict:
    audio = validate_audio_manifest(audio_manifest, scene_count)
    source_check = validate_animation_source(source, scene_count)
    video = inspect_rendered_video(script_path, media_dir) if render_passed else {
        "video_metadata_passed": False, "issues": ["Render did not complete successfully."]}
    return {
        "syntax_passed": bool(syntax_passed),
        "render_passed": bool(render_passed and video.get("video_metadata_passed")),
        "audio_passed": audio["audio_passed"],
        "source_passed": source_check["source_passed"],
        "audio_check": audio, "source_check": source_check, "video_check": video,
        "required_checks_passed": bool(syntax_passed and render_passed and audio["audio_passed"]
                                       and source_check["source_passed"] and video.get("video_metadata_passed")),
    }
