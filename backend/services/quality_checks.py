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
        previous_end = -1.0
        for word in item.get("word_timestamps") or []:
            start, end = float(word.get("start", -1)), float(word.get("end", -1))
            if start < previous_end or end < start:
                issues.append(f"Scene {item.get('scene_index')} has non-monotonic word timestamps.")
                break
            previous_end = end
        if not item.get("word_timestamps"):
            issues.append(f"Scene {item.get('scene_index')} has no word-level timing data.")
    return {"audio_passed": not issues, "issues": issues}


def validate_animation_source(source: str, expected_scene_count: int) -> dict:
    issues = []
    try:
        tree = ast.parse(source)
    except SyntaxError as exc:
        return {"source_passed": False, "scene_lifecycle_passed": False,
                "issues": [f"AST parse failed: {exc}"]}
    scene_methods = [
        node for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef) and node.name.startswith("scene_")
    ]
    methods = {node.name for node in scene_methods}
    missing = [
        f"scene_{index:02d}" for index in range(1, expected_scene_count + 1)
        if f"scene_{index:02d}" not in methods
    ]
    if missing:
        issues.append("Missing generated scene methods: " + ", ".join(missing))
    sound_calls = sum(
        1 for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
        and node.func.attr == "add_sound"
    )
    if sound_calls != expected_scene_count:
        issues.append(f"Expected exactly {expected_scene_count} scene audio calls, found {sound_calls}.")
    code_calls = sum(
        1 for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
        and node.func.id == "make_code_block"
    )
    if code_calls == 0:
        issues.append("Scene methods must render code with make_code_block from manim-code-blocks-redux.")

    construct = next(
        (node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef) and node.name == "construct"),
        None,
    )
    clear_calls = 0
    if construct:
        clear_calls = sum(
            1 for node in ast.walk(construct)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
            and isinstance(node.func.value, ast.Name) and node.func.value.id == "self"
            and node.func.attr == "clear"
        )
    lifecycle_passed = clear_calls >= expected_scene_count * 2
    if not lifecycle_passed:
        issues.append(
            f"Scene lifecycle must clear the canvas before and after every scene; found {clear_calls} clear calls."
        )
    return {"source_passed": not issues, "scene_lifecycle_passed": lifecycle_passed,
            "clear_calls": clear_calls, "issues": issues}


def _extract_review_frames(video: Path, media_dir: Path, duration: float) -> list[dict]:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg or duration <= 0:
        return []
    frame_dir = Path(media_dir) / "review_frames"
    frame_dir.mkdir(parents=True, exist_ok=True)
    samples = []
    for index, fraction in enumerate((0.12, 0.32, 0.52, 0.72, 0.90), start=1):
        timestamp = min(max(0.0, duration * fraction), max(0.0, duration - 0.1))
        frame_path = frame_dir / f"sample_{index:02d}.jpg"
        result = subprocess.run([
            ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
            "-ss", f"{timestamp:.3f}", "-i", str(video), "-frames:v", "1",
            "-vf", "scale=768:-1", "-q:v", "5", str(frame_path),
        ], capture_output=True, text=True)
        if result.returncode == 0 and frame_path.exists() and frame_path.stat().st_size > 512:
            samples.append({"timestamp_seconds": round(timestamp, 3), "path": str(frame_path)})
    return samples


def inspect_rendered_video(script_path: Path, media_dir: Path) -> dict:
    media_dir = Path(media_dir).resolve()
    candidates = [
        path for path in media_dir.rglob("*.mp4")
        if script_path.stem in str(path)
    ]
    if not candidates:
        return {"video_metadata_passed": False, "frame_samples": [],
                "issues": ["No rendered MP4 found inside this run's media directory."]}
    video = max(candidates, key=lambda path: path.stat().st_mtime)
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        return {"video_metadata_passed": False, "video_path": str(video), "frame_samples": [],
                "issues": ["ffprobe is required for rendered-video quality checks."]}
    process = subprocess.run([
        ffprobe, "-v", "error", "-show_entries",
        "format=duration:stream=codec_type,width,height,r_frame_rate",
        "-of", "json", str(video),
    ], capture_output=True, text=True)
    if process.returncode:
        return {"video_metadata_passed": False, "video_path": str(video),
                "frame_samples": [], "issues": [process.stderr[-1000:]]}
    metadata = json.loads(process.stdout)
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
    frames = _extract_review_frames(video, media_dir, duration) if duration > 0 else []
    return {
        "video_metadata_passed": not issues, "video_path": str(video),
        "duration_seconds": duration, "streams": streams, "frame_samples": frames,
        "issues": issues,
        "frame_sampling_note": "Up to five evenly distributed frames are supplied to the existing Review Agent when extraction is available.",
    }


def build_quality_report(source: str, script_path: Path, media_dir: Path,
                         audio_manifest: list[dict], scene_count: int,
                         syntax_passed: bool, render_passed: bool) -> dict:
    audio = validate_audio_manifest(audio_manifest, scene_count)
    source_check = validate_animation_source(source, scene_count)
    video = inspect_rendered_video(script_path, media_dir) if render_passed else {
        "video_metadata_passed": False, "frame_samples": [],
        "issues": ["Render did not complete successfully."],
    }
    return {
        "syntax_passed": bool(syntax_passed),
        "render_passed": bool(render_passed and video.get("video_metadata_passed")),
        "audio_passed": audio["audio_passed"],
        "source_passed": source_check["source_passed"],
        "scene_lifecycle_passed": source_check["scene_lifecycle_passed"],
        "audio_check": audio, "source_check": source_check, "video_check": video,
        "required_checks_passed": bool(
            syntax_passed and render_passed and audio["audio_passed"]
            and source_check["source_passed"] and source_check["scene_lifecycle_passed"]
            and video.get("video_metadata_passed")
        ),
    }
