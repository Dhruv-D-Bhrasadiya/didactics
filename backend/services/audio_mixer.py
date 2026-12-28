"""Manim-integrated audio mixer, subtitle generator, and final ffmpeg muxer.

Designed for external per-scene muxing:
- Never truncates narration: clones the final video frame (`tpad`) when video < audio.
- Pads audio (`apad`) cleanly when audio < video.
- Normalizes narration loudness (`loudnorm`) when ffmpeg supports it.
- Generates synchronized SRT and VTT captions from word timestamps.
- Concatenates all per-scene muxed clips into one verified `final_lesson.mp4`.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any


def _format_srt_ts(seconds: float) -> str:
    ms_total = max(0, int(round(seconds * 1000)))
    hours, rem = divmod(ms_total, 3_600_000)
    minutes, rem = divmod(rem, 60_000)
    secs, ms = divmod(rem, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{ms:03d}"


def _format_vtt_ts(seconds: float) -> str:
    return _format_srt_ts(seconds).replace(",", ".")


def _chunk_words_to_cues(words: list[dict], max_words: int = 12, max_chars: int = 68) -> list[dict]:
    cues: list[dict] = []
    buf: list[dict] = []
    char_len = 0
    for w in words:
        token = str(w.get("word", "")).strip()
        if not token:
            continue
        add_len = len(token) + (1 if buf else 0)
        if buf and (len(buf) >= max_words or char_len + add_len > max_chars):
            cues.append({
                "start": float(buf[0].get("start", 0.0)),
                "end": float(buf[-1].get("end", buf[0].get("start", 0.0) + 0.5)),
                "text": " ".join(str(x.get("word", "")).strip() for x in buf),
            })
            buf = []
            char_len = 0
        buf.append(w)
        char_len += len(token) + (1 if len(buf) > 1 else 0)
    if buf:
        cues.append({
            "start": float(buf[0].get("start", 0.0)),
            "end": float(buf[-1].get("end", buf[0].get("start", 0.0) + 0.5)),
            "text": " ".join(str(x.get("word", "")).strip() for x in buf),
        })
    return cues


def generate_subtitles(
    audio_manifest: list[dict],
    scene_offsets: dict[int, float],
    output_dir: Path,
    lead_in_seconds: float = 0.25,
) -> tuple[Path, Path]:
    """Generate unified SRT and VTT subtitle files aligned to muxed timeline offsets."""
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    srt_path = output_dir / "subtitles.srt"
    vtt_path = output_dir / "subtitles.vtt"

    srt_blocks: list[str] = []
    vtt_blocks: list[str] = ["WEBVTT", ""]
    cue_num = 1

    for entry in sorted(audio_manifest, key=lambda item: item["scene_index"]):
        idx = entry["scene_index"]
        offset = float(scene_offsets.get(idx, 0.0)) + lead_in_seconds
        words = entry.get("word_timestamps") or []
        if words:
            cues = _chunk_words_to_cues(words)
        else:
            dur = max(0.5, float(entry.get("duration_seconds", 1.0)))
            cues = [{"start": 0.0, "end": dur, "text": str(entry.get("original_text", ""))}]
        for cue in cues:
            s = offset + cue["start"]
            e = max(s + 0.2, offset + cue["end"])
            text = cue["text"].strip()
            if not text:
                continue
            srt_blocks.append(f"{cue_num}\n{_format_srt_ts(s)} --> {_format_srt_ts(e)}\n{text}\n")
            vtt_blocks.append(f"{_format_vtt_ts(s)} --> {_format_vtt_ts(e)}\n{text}\n")
            cue_num += 1

    srt_path.write_text("\n".join(srt_blocks), encoding="utf-8")
    vtt_path.write_text("\n".join(vtt_blocks), encoding="utf-8")
    return srt_path, vtt_path


def probe_media_duration(path: Path) -> float:
    ffprobe = shutil.which("ffprobe")
    if not ffprobe or not Path(path).exists():
        return 0.0
    proc = subprocess.run(
        [
            ffprobe, "-v", "error", "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1", str(path),
        ],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        return 0.0
    try:
        return float((proc.stdout or "0").strip())
    except ValueError:
        return 0.0


def mux_scene_clip(
    video_path: Path,
    audio_path: Path,
    output_path: Path,
    *,
    lead_in_seconds: float = 0.25,
    lead_out_seconds: float = 0.35,
    audio_duration_hint: float = 0.0,
) -> dict[str, Any]:
    """Combine one silent Manim clip with its narration track without truncating audio."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        return {"ok": False, "error": "ffmpeg is not installed on PATH."}
    video_path = Path(video_path)
    audio_path = Path(audio_path)
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    video_dur = probe_media_duration(video_path)
    audio_dur = probe_media_duration(audio_path) or audio_duration_hint
    target_dur = max(video_dur, audio_dur + lead_in_seconds + lead_out_seconds)
    pad_video = max(0.0, target_dur - video_dur)
    delay_ms = max(0, int(round(lead_in_seconds * 1000)))

    # Video filter: clone final frame when narration exceeds clip length.
    vf = f"tpad=stop_mode=clone:stop_duration={pad_video:.3f},format=yuv420p"
    # Audio filter: delay lead-in, normalize loudness gently, pad trailing silence to target length.
    af = (
        f"aresample=44100,"
        f"adelay={delay_ms}|{delay_ms},"
        f"loudnorm=I=-16:TP=-1.5:LRA=11,"
        f"apad=whole_dur={target_dur:.3f}"
    )

    cmd = [
        ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
        "-i", str(video_path),
        "-i", str(audio_path),
        "-filter_complex", f"[0:v]{vf}[v];[1:a]{af}[a]",
        "-map", "[v]", "-map", "[a]",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
        "-c:a", "aac", "-b:a", "192k", "-ac", "2", "-ar", "44100",
        "-t", f"{target_dur:.3f}",
        "-movflags", "+faststart",
        str(output_path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0 or not output_path.exists():
        return {"ok": False, "error": (proc.stderr or "ffmpeg scene mux failed.")[-1000:]}

    muxed_dur = probe_media_duration(output_path) or target_dur
    return {
        "ok": True,
        "muxed_path": str(output_path.resolve()),
        "video_duration_seconds": round(video_dur, 3),
        "audio_duration_seconds": round(audio_dur, 3),
        "muxed_duration_seconds": round(muxed_dur, 3),
        "video_padded_seconds": round(pad_video, 3),
        "drift_seconds": round(video_dur - audio_dur, 3),
    }


def mix_and_mux_scenes(
    scene_clips: dict[int, Path],
    audio_manifest: list[dict],
    output_dir: Path,
    *,
    lead_in_seconds: float = 0.25,
    lead_out_seconds: float = 0.35,
    embed_soft_subtitles: bool = True,
) -> dict[str, Any]:
    """Mux every scene clip with narration, generate SRT/VTT captions, and concatenate into final MP4."""
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    muxed_dir = output_dir / "muxed_scenes"
    muxed_dir.mkdir(parents=True, exist_ok=True)

    ffmpeg = shutil.which("ffmpeg")
    ordered_audio = sorted(audio_manifest, key=lambda item: item["scene_index"])
    scene_records: list[dict[str, Any]] = []
    scene_offsets: dict[int, float] = {}
    cursor = 0.0

    if not ffmpeg:
        # Still emit captions and manifest metadata so callers know what is missing.
        for item in ordered_audio:
            idx = item["scene_index"]
            scene_offsets[idx] = cursor
            dur = float(item.get("duration_seconds", 0.0)) + lead_in_seconds + lead_out_seconds
            cursor += dur
        srt_path, vtt_path = generate_subtitles(ordered_audio, scene_offsets, output_dir, lead_in_seconds)
        return {
            "mux_passed": False,
            "error": "ffmpeg is not installed on PATH; install ffmpeg to mux final MP4.",
            "final_video_path": None,
            "srt_path": str(srt_path.resolve()),
            "vtt_path": str(vtt_path.resolve()),
            "scenes": [],
            "total_duration_seconds": round(cursor, 3),
        }

    muxed_paths: list[Path] = []
    for item in ordered_audio:
        idx = item["scene_index"]
        clip = scene_clips.get(idx)
        audio_path = Path(item.get("audio_path", ""))
        if clip is None or not Path(clip).exists():
            return {
                "mux_passed": False,
                "error": f"Missing rendered Manim clip for scene {idx}.",
                "final_video_path": None,
                "scenes": scene_records,
            }
        if not audio_path.exists():
            return {
                "mux_passed": False,
                "error": f"Missing audio file for scene {idx}: {audio_path}",
                "final_video_path": None,
                "scenes": scene_records,
            }
        scene_out = muxed_dir / f"scene_{idx:02d}_muxed.mp4"
        res = mux_scene_clip(
            Path(clip),
            audio_path,
            scene_out,
            lead_in_seconds=lead_in_seconds,
            lead_out_seconds=lead_out_seconds,
            audio_duration_hint=float(item.get("duration_seconds", 0.0)),
        )
        if not res.get("ok"):
            return {
                "mux_passed": False,
                "error": f"Scene {idx} mux failed: {res.get('error')}",
                "final_video_path": None,
                "scenes": scene_records,
            }
        scene_offsets[idx] = round(cursor, 3)
        dur = float(res["muxed_duration_seconds"])
        scene_records.append({
            "scene_index": idx,
            "start_offset_seconds": round(cursor, 3),
            "end_offset_seconds": round(cursor + dur, 3),
            **res,
        })
        muxed_paths.append(scene_out)
        cursor += dur

    srt_path, vtt_path = generate_subtitles(ordered_audio, scene_offsets, output_dir, lead_in_seconds)

    concat_list = output_dir / "concat_list.txt"
    concat_lines = [f"file '{str(p.resolve()).replace(chr(39), chr(39) + chr(92) + chr(39) + chr(39))}'" for p in muxed_paths]
    concat_list.write_text("\n".join(concat_lines) + "\n", encoding="utf-8")

    raw_final = output_dir / "final_lesson_nosubs.mp4"
    final_path = output_dir / "final_lesson.mp4"

    concat_cmd = [
        ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
        "-f", "concat", "-safe", "0", "-i", str(concat_list),
        "-c", "copy", "-movflags", "+faststart",
        str(raw_final if embed_soft_subtitles else final_path),
    ]
    proc = subprocess.run(concat_cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        return {
            "mux_passed": False,
            "error": f"Final concatenation failed: {(proc.stderr or '')[-1000:]}",
            "final_video_path": None,
            "srt_path": str(srt_path.resolve()),
            "vtt_path": str(vtt_path.resolve()),
            "scenes": scene_records,
        }

    subtitles_embedded = False
    if embed_soft_subtitles and srt_path.exists() and srt_path.stat().st_size > 0:
        sub_cmd = [
            ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
            "-i", str(raw_final),
            "-i", str(srt_path),
            "-c:v", "copy", "-c:a", "copy", "-c:s", "mov_text",
            "-metadata:s:s:0", "language=eng",
            "-movflags", "+faststart",
            str(final_path),
        ]
        sub_proc = subprocess.run(sub_cmd, capture_output=True, text=True)
        if sub_proc.returncode == 0 and final_path.exists():
            subtitles_embedded = True
            raw_final.unlink(missing_ok=True)
        else:
            raw_final.replace(final_path)
    elif raw_final.exists() and not final_path.exists():
        raw_final.replace(final_path)

    total_dur = probe_media_duration(final_path) or cursor
    manifest = {
        "mux_passed": final_path.exists() and final_path.stat().st_size > 1024,
        "final_video_path": str(final_path.resolve()),
        "srt_path": str(srt_path.resolve()),
        "vtt_path": str(vtt_path.resolve()),
        "subtitles_embedded": subtitles_embedded,
        "total_duration_seconds": round(total_dur, 3),
        "scene_count": len(scene_records),
        "scenes": scene_records,
    }
    (output_dir / "mux_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest
