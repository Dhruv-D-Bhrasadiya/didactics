import ast
import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

from backend.configs import MAX_REVIEW_FRAMES

_DEPRECATED_APIS = {"ShowCreation", "TextMobject", "TexMobject", "FadeInFrom", "FadeOutAndShift", "GraphScene"}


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
        return {
            "source_passed": False,
            "scene_lifecycle_passed": False,
            "issues": [f"AST parse failed: {exc}"],
        }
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

    for node in scene_methods:
        for child in ast.walk(node):
            if isinstance(child, ast.Name) and child.id in _DEPRECATED_APIS:
                issues.append(f"{node.name} uses deprecated Manim API '{child.id}'.")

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
    return {
        "source_passed": not issues,
        "scene_lifecycle_passed": lifecycle_passed,
        "clear_calls": clear_calls,
        "issues": issues,
    }


def analyze_frame_image(frame_path: Path) -> dict[str, Any]:
    """Deterministic Pillow checks: blank/all-black frame and edge-clipping detection."""
    try:
        from PIL import Image, ImageStat
    except ImportError:
        return {"analyzed": False, "blank": False, "edge_clip_warning": False}

    try:
        with Image.open(frame_path) as img:
            gray = img.convert("L")
            stat = ImageStat.Stat(gray)
            mean_lum = float(stat.mean[0])
            stddev = float(stat.stddev[0])
            blank = mean_lum < 1.5 and stddev < 2.0

            w, h = gray.size
            border = 4
            pixels = gray.load()
            border_total = 0
            border_bright = 0
            for x in range(w):
                for y in range(min(border, h)):
                    border_total += 1
                    if pixels[x, y] > 45:
                        border_bright += 1
                for y in range(max(0, h - border), h):
                    border_total += 1
                    if pixels[x, y] > 45:
                        border_bright += 1
            for y in range(border, max(border, h - border)):
                for x in range(min(border, w)):
                    border_total += 1
                    if pixels[x, y] > 45:
                        border_bright += 1
                for x in range(max(0, w - border), w):
                    border_total += 1
                    if pixels[x, y] > 45:
                        border_bright += 1
            edge_ratio = border_bright / max(1, border_total)
            return {
                "analyzed": True,
                "blank": blank,
                "edge_clip_warning": edge_ratio > 0.08,
                "edge_bright_ratio": round(edge_ratio, 4),
                "mean_luminance": round(mean_lum, 2),
                "stddev_luminance": round(stddev, 2),
            }
    except Exception as exc:
        return {"analyzed": False, "blank": False, "edge_clip_warning": False, "error": str(exc)}


def _extract_review_frames(
    video: Path,
    media_dir: Path,
    duration: float,
    audio_manifest: list[dict] | None = None,
    max_frames: int | None = None,
) -> tuple[list[dict], list[str]]:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg or duration <= 0:
        return [], []
    cap = max(1, max_frames or MAX_REVIEW_FRAMES)
    frame_dir = Path(media_dir) / "review_frames"
    frame_dir.mkdir(parents=True, exist_ok=True)

    # Map sample timestamps to scenes using cumulative audio durations when available.
    targets: list[tuple[int | None, float]] = []
    if audio_manifest:
        ordered = sorted(audio_manifest, key=lambda item: item["scene_index"])
        total_audio = sum(max(0.1, float(item.get("duration_seconds", 0.0) or 0.0)) for item in ordered)
        scale = (duration / total_audio) if total_audio > 0 else 1.0
        cursor = 0.0
        for item in ordered:
            seg_dur = max(0.1, float(item.get("duration_seconds", 0.0) or 0.0)) * scale
            mid_ts = min(max(0.0, cursor + seg_dur * 0.55), max(0.0, duration - 0.1))
            targets.append((int(item["scene_index"]), mid_ts))
            cursor += seg_dur
        if len(targets) > cap:
            step = len(targets) / cap
            targets = [targets[min(len(targets) - 1, int(i * step))] for i in range(cap)]
    else:
        for frac in (0.12, 0.32, 0.52, 0.72, 0.90):
            targets.append((None, min(max(0.0, duration * frac), max(0.0, duration - 0.1))))

    samples: list[dict] = []
    warnings: list[str] = []
    for index, (scene_idx, timestamp) in enumerate(targets, start=1):
        label = f"scene_{scene_idx:02d}" if scene_idx is not None else f"sample_{index:02d}"
        frame_path = frame_dir / f"{label}.jpg"
        result = subprocess.run([
            ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
            "-ss", f"{timestamp:.3f}", "-i", str(video), "-frames:v", "1",
            "-vf", "scale=768:-1", "-q:v", "5", str(frame_path),
        ], capture_output=True, text=True)
        if result.returncode == 0 and frame_path.exists() and frame_path.stat().st_size > 512:
            metrics = analyze_frame_image(frame_path)
            if metrics.get("blank"):
                warnings.append(f"Scene {scene_idx or index} frame at {timestamp:.2f}s appears blank/all-black.")
            if metrics.get("edge_clip_warning"):
                warnings.append(f"Scene {scene_idx or index} frame at {timestamp:.2f}s may have edge clipping.")
            samples.append({
                "scene_index": scene_idx,
                "timestamp_seconds": round(timestamp, 3),
                "path": str(frame_path),
                "pixel_checks": metrics,
            })
    return samples, warnings


def inspect_rendered_video(
    script_path: Path,
    media_dir: Path,
    audio_manifest: list[dict] | None = None,
) -> dict:
    media_dir = Path(media_dir).resolve()
    candidates = [path for path in media_dir.rglob("*.mp4") if script_path.stem in str(path)]
    if not candidates:
        return {
            "video_metadata_passed": False,
            "frame_samples": [],
            "pixel_warnings": [],
            "issues": ["No rendered MP4 found inside this run's media directory."],
        }
    video = max(candidates, key=lambda path: path.stat().st_mtime)
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        return {
            "video_metadata_passed": False,
            "video_path": str(video),
            "frame_samples": [],
            "pixel_warnings": [],
            "issues": ["ffprobe is required for rendered-video quality checks."],
        }
    process = subprocess.run([
        ffprobe, "-v", "error", "-show_entries",
        "format=duration:stream=codec_type,width,height,r_frame_rate",
        "-of", "json", str(video),
    ], capture_output=True, text=True)
    if process.returncode:
        return {
            "video_metadata_passed": False,
            "video_path": str(video),
            "frame_samples": [],
            "pixel_warnings": [],
            "issues": [process.stderr[-1000:]],
        }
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

    total_audio = sum(float(item.get("duration_seconds", 0.0) or 0.0) for item in (audio_manifest or []))
    audio_truncated = bool(total_audio > 0 and duration > 0 and duration + 0.75 < total_audio)
    if audio_truncated:
        issues.append(
            f"Rendered video ({duration:.2f}s) is shorter than total narration audio ({total_audio:.2f}s); audio may be cut off."
        )

    frames, pixel_warnings = _extract_review_frames(video, media_dir, duration, audio_manifest=audio_manifest) if duration > 0 else ([], [])
    return {
        "video_metadata_passed": not issues,
        "video_path": str(video),
        "duration_seconds": duration,
        "expected_audio_seconds": round(total_audio, 3),
        "audio_truncated": audio_truncated,
        "streams": streams,
        "frame_samples": frames,
        "pixel_warnings": pixel_warnings,
        "issues": issues,
        "frame_sampling_note": f"Up to {MAX_REVIEW_FRAMES} scene-mapped frames sampled with Pillow blank/edge-clip checks.",
    }


def build_quality_report(
    source: str,
    script_path: Path,
    media_dir: Path,
    audio_manifest: list[dict],
    scene_count: int,
    syntax_passed: bool,
    render_passed: bool,
) -> dict:
    audio = validate_audio_manifest(audio_manifest, scene_count)
    source_check = validate_animation_source(source, scene_count)
    video = inspect_rendered_video(script_path, media_dir, audio_manifest=audio_manifest) if render_passed else {
        "video_metadata_passed": False,
        "frame_samples": [],
        "pixel_warnings": [],
        "issues": ["Render did not complete successfully."],
    }
    return {
        "syntax_passed": bool(syntax_passed),
        "render_passed": bool(render_passed and video.get("video_metadata_passed")),
        "audio_passed": audio["audio_passed"],
        "source_passed": source_check["source_passed"],
        "scene_lifecycle_passed": source_check["scene_lifecycle_passed"],
        "pixel_warnings": video.get("pixel_warnings", []),
        "audio_check": audio,
        "source_check": source_check,
        "video_check": video,
        "required_checks_passed": bool(
            syntax_passed
            and render_passed
            and audio["audio_passed"]
            and source_check["source_passed"]
            and source_check["scene_lifecycle_passed"]
            and video.get("video_metadata_passed")
        ),
    }
