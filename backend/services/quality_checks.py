import ast
import json
import shutil
import subprocess
from pathlib import Path
from typing import Any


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


def validate_animation_source(
    source: str,
    expected_scene_count: int,
    mux_mode: str = "external",
) -> dict:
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

    sound_calls = sum(
        1 for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
        and node.func.attr == "add_sound"
    )
    if mux_mode == "manim_embedded" and sound_calls != expected_scene_count:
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
        "mux_mode": mux_mode,
        "issues": issues,
    }


def analyze_frame_image(frame_path: Path) -> dict[str, Any]:
    """Run deterministic visual checks on an extracted frame via Pillow (if installed)."""
    try:
        from PIL import Image, ImageStat
    except ImportError:
        return {"analyzed": False, "blank": False, "edge_clip_warning": False, "mean_luminance": None}

    try:
        with Image.open(frame_path) as img:
            rgb = img.convert("RGB")
            gray = rgb.convert("L")
            stat = ImageStat.Stat(gray)
            mean_lum = float(stat.mean[0])
            stddev = float(stat.stddev[0])
            blank = mean_lum < 1.5 and stddev < 2.0

            # Edge-clipping heuristic: check fraction of bright pixels touching the outermost 4px border.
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
            edge_clip = edge_ratio > 0.08

            # Compact quantized thumbnail signature for frozen-frame comparison.
            resized = gray.resize((32, 18))
            thumb = list(resized.get_flattened_data()) if hasattr(resized, "get_flattened_data") else list(resized.getdata())
            return {
                "analyzed": True,
                "blank": blank,
                "edge_clip_warning": edge_clip,
                "edge_bright_ratio": round(edge_ratio, 4),
                "mean_luminance": round(mean_lum, 2),
                "stddev_luminance": round(stddev, 2),
                "width": w,
                "height": h,
                "_signature": thumb,
            }
    except Exception as exc:
        return {"analyzed": False, "blank": False, "edge_clip_warning": False, "error": str(exc)}


def _frame_diff_ratio(sig_a: list[int] | None, sig_b: list[int] | None) -> float | None:
    if not sig_a or not sig_b or len(sig_a) != len(sig_b):
        return None
    diff = sum(abs(a - b) for a, b in zip(sig_a, sig_b)) / (len(sig_a) * 255.0)
    return round(diff, 5)


def extract_per_scene_frames(
    scene_clips: dict[int, Path],
    media_dir: Path,
    fractions: tuple[float, ...] = (0.15, 0.50, 0.85),
) -> tuple[list[dict], list[str]]:
    """Extract start/mid/end keyframes from every per-scene clip and run deterministic pixel QA."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        return [], ["ffmpeg unavailable for per-scene keyframe extraction."]
    frame_dir = Path(media_dir) / "review_frames"
    frame_dir.mkdir(parents=True, exist_ok=True)
    samples: list[dict] = []
    warnings: list[str] = []

    for scene_idx in sorted(scene_clips):
        clip = Path(scene_clips[scene_idx])
        if not clip.exists():
            warnings.append(f"Scene {scene_idx} clip missing for keyframe extraction.")
            continue
        duration = _probe_duration(clip)
        if duration <= 0:
            warnings.append(f"Scene {scene_idx} clip has invalid duration.")
            continue
        prev_sig = None
        frozen_pairs = 0
        for f_idx, frac in enumerate(fractions, start=1):
            ts = min(max(0.0, duration * frac), max(0.0, duration - 0.08))
            frame_path = frame_dir / f"scene_{scene_idx:02d}_f{f_idx:02d}.jpg"
            proc = subprocess.run([
                ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
                "-ss", f"{ts:.3f}", "-i", str(clip), "-frames:v", "1",
                "-vf", "scale=768:-1", "-q:v", "5", str(frame_path),
            ], capture_output=True, text=True)
            if proc.returncode != 0 or not frame_path.exists() or frame_path.stat().st_size <= 512:
                continue
            metrics = analyze_frame_image(frame_path)
            sig = metrics.pop("_signature", None)
            if metrics.get("blank"):
                warnings.append(f"Scene {scene_idx} frame at {ts:.2f}s appears blank/all-black.")
            if metrics.get("edge_clip_warning"):
                warnings.append(
                    f"Scene {scene_idx} frame at {ts:.2f}s has bright content hugging the frame edge (possible clipping)."
                )
            diff = _frame_diff_ratio(prev_sig, sig)
            if diff is not None and diff < 0.002:
                frozen_pairs += 1
            prev_sig = sig
            samples.append({
                "scene_index": scene_idx,
                "timestamp_seconds": round(ts, 3),
                "path": str(frame_path.resolve()),
                "pixel_checks": metrics,
            })
        if frozen_pairs >= len(fractions) - 1 and len(fractions) >= 2:
            warnings.append(f"Scene {scene_idx} appears visually static/frozen across all sampled frames.")
    return samples, warnings


def _probe_duration(video: Path) -> float:
    ffprobe = shutil.which("ffprobe")
    if not ffprobe or not video.exists():
        return 0.0
    proc = subprocess.run([
        ffprobe, "-v", "error", "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1", str(video),
    ], capture_output=True, text=True)
    if proc.returncode != 0:
        return 0.0
    try:
        return float((proc.stdout or "0").strip())
    except ValueError:
        return 0.0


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
            metrics = analyze_frame_image(frame_path)
            metrics.pop("_signature", None)
            samples.append({
                "scene_index": None,
                "timestamp_seconds": round(timestamp, 3),
                "path": str(frame_path),
                "pixel_checks": metrics,
            })
    return samples


def inspect_rendered_video(script_path: Path, media_dir: Path, video_override: Path | None = None) -> dict:
    media_dir = Path(media_dir).resolve()
    if video_override and Path(video_override).exists():
        video = Path(video_override).resolve()
    else:
        candidates = [
            path for path in media_dir.rglob("*.mp4")
            if script_path.stem in str(path) or path.name == "final_lesson.mp4"
        ]
        if not candidates:
            return {
                "video_metadata_passed": False,
                "frame_samples": [],
                "issues": ["No rendered MP4 found inside this run's media directory."],
            }
        video = max(candidates, key=lambda path: path.stat().st_mtime)

    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        return {
            "video_metadata_passed": False,
            "video_path": str(video),
            "frame_samples": [],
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
    frames = _extract_review_frames(video, media_dir, duration) if duration > 0 else []
    return {
        "video_metadata_passed": not issues,
        "video_path": str(video),
        "duration_seconds": duration,
        "streams": streams,
        "frame_samples": frames,
        "issues": issues,
        "frame_sampling_note": "Sampled frames include deterministic blank/edge-clip pixel checks.",
    }


def build_quality_report(
    source: str,
    script_path: Path,
    media_dir: Path,
    audio_manifest: list[dict],
    scene_count: int,
    syntax_passed: bool,
    render_passed: bool,
    *,
    scene_clips: dict[int, Path] | None = None,
    mux_manifest: dict | None = None,
    mux_mode: str = "external",
) -> dict:
    audio = validate_audio_manifest(audio_manifest, scene_count)
    source_check = validate_animation_source(source, scene_count, mux_mode=mux_mode)

    final_override = Path(mux_manifest["final_video_path"]) if (mux_manifest and mux_manifest.get("final_video_path")) else None
    video = inspect_rendered_video(script_path, media_dir, video_override=final_override) if render_passed else {
        "video_metadata_passed": False,
        "frame_samples": [],
        "issues": ["Render did not complete successfully."],
    }

    pixel_warnings: list[str] = []
    if scene_clips and render_passed:
        per_scene_frames, pixel_warnings = extract_per_scene_frames(scene_clips, media_dir)
        if per_scene_frames:
            video["frame_samples"] = per_scene_frames
            video["frame_sampling_note"] = (
                f"Extracted {len(per_scene_frames)} per-scene keyframes (start/mid/end) "
                "with Pillow blank, frozen, and edge-clip checks."
            )

    # Check per-scene audio/video duration drift when mux manifest is available
    sync_warnings: list[str] = []
    if mux_manifest:
        for rec in mux_manifest.get("scenes") or []:
            drift = abs(float(rec.get("drift_seconds", 0.0)))
            if drift > 3.0:
                sync_warnings.append(
                    f"Scene {rec.get('scene_index')} video/audio duration drift is {drift:.2f}s."
                )

    mux_passed = bool(mux_manifest.get("mux_passed", True)) if mux_manifest is not None else True

    return {
        "syntax_passed": bool(syntax_passed),
        "render_passed": bool(render_passed and video.get("video_metadata_passed")),
        "audio_passed": audio["audio_passed"],
        "source_passed": source_check["source_passed"],
        "scene_lifecycle_passed": source_check["scene_lifecycle_passed"],
        "mux_passed": mux_passed,
        "pixel_warnings": pixel_warnings,
        "sync_warnings": sync_warnings,
        "audio_check": audio,
        "source_check": source_check,
        "video_check": video,
        "mux_manifest": mux_manifest,
        "required_checks_passed": bool(
            syntax_passed
            and render_passed
            and audio["audio_passed"]
            and source_check["source_passed"]
            and source_check["scene_lifecycle_passed"]
            and video.get("video_metadata_passed")
            and mux_passed
        ),
    }
