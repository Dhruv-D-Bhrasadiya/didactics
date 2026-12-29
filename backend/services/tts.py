import base64
import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Callable, Literal

from elevenlabs.client import ElevenLabs
from gtts import gTTS
from mutagen.mp3 import MP3

from backend.schemas.storyboard_schema import StoryboardOutput
from backend.configs import ELEVENLABS_API_KEY, DEFAULT_ELEVENLABS_VOICE_ID, DEFAULT_ELEVENLABS_MODEL_ID


def normalize_pronunciation(text: str) -> tuple[str, list[dict]]:
    replacements = {
        "O(N^2)": "order N squared", "O(N)": "order N", "O(1)": "order one",
        "O(log N)": "order log N", "O(N log N)": "order N log N",
        "DFS": "depth first search", "BFS": "breadth first search",
        "DP": "dynamic programming", "API": "A P I", "SQL": "sequel",
    }
    configured = os.getenv("TTS_PRONUNCIATION_MAP_JSON", "")
    if configured:
        try:
            replacements.update(json.loads(configured))
        except (ValueError, TypeError):
            pass
    normalized, changes = text, []
    for source, spoken in sorted(replacements.items(), key=lambda item: len(item[0]), reverse=True):
        updated = re.sub(re.escape(source), spoken, normalized, flags=re.IGNORECASE)
        if updated != normalized:
            changes.append({"original": source, "spoken": spoken})
            normalized = updated
    return normalized, changes


def _save_with_gtts(text: str, filepath: Path) -> None:
    gTTS(text=text, lang="en", slow=False).save(str(filepath))


def _character_alignment_to_words(text: str, alignment: dict) -> list[dict]:
    chars = alignment.get("characters") or []
    starts = alignment.get("character_start_times_seconds") or []
    ends = alignment.get("character_end_times_seconds") or []
    if not (len(chars) == len(starts) == len(ends)):
        return []
    words, current, word_start, word_end = [], [], None, None
    for char, start, end in zip(chars, starts, ends):
        if char.isspace():
            if current:
                words.append({"word": "".join(current), "start": float(word_start), "end": float(word_end)})
                current, word_start, word_end = [], None, None
        else:
            if word_start is None:
                word_start = start
            word_end = end
            current.append(char)
    if current:
        words.append({"word": "".join(current), "start": float(word_start), "end": float(word_end)})
    return words


def _save_with_elevenlabs(client: ElevenLabs, text: str, filepath: Path, voice_id: str, model_id: str):
    response = client.text_to_speech.convert_with_timestamps(
        text=text, voice_id=voice_id, model_id=model_id, output_format="mp3_44100_128")
    audio_b64 = (getattr(response, "audio_base_64", None)
                 or getattr(response, "audio_base64", None))
    alignment = getattr(response, "alignment", None) or getattr(response, "normalized_alignment", None)
    if isinstance(response, dict):
        audio_b64 = response.get("audio_base_64") or response.get("audio_base64") or audio_b64
        alignment = response.get("alignment") or response.get("normalized_alignment") or alignment
    if not audio_b64:
        raise RuntimeError("ElevenLabs timestamp response did not include audio_base_64.")
    filepath.write_bytes(base64.b64decode(audio_b64))
    if alignment is None:
        return []
    if not isinstance(alignment, dict):
        alignment = alignment.model_dump() if hasattr(alignment, "model_dump") else vars(alignment)
    return _character_alignment_to_words(text, alignment)


def _estimated_word_alignment(text: str, duration: float) -> list[dict]:
    words = re.findall(r"\S+", text)
    if not words:
        return []
    weights = [max(1, sum(ch.isalnum() for ch in word)) for word in words]
    total, cursor, result = sum(weights), 0.0, []
    for word, weight in zip(words, weights):
        end = cursor + duration * weight / total
        result.append({"word": word, "start": round(cursor, 3), "end": round(end, 3)})
        cursor = end
    return result


def validate_audio_file(filepath: Path, expected_text: str) -> dict:
    if not filepath.exists() or filepath.stat().st_size < 512:
        raise RuntimeError(f"Audio quality gate failed: missing or empty audio file {filepath}.")
    info = MP3(str(filepath))
    duration = float(info.info.length)
    if duration <= 0.15:
        raise RuntimeError(f"Audio quality gate failed: implausible duration {duration:.2f}s.")
    ffmpeg = shutil.which("ffmpeg")
    volume_report = ""
    if ffmpeg:
        proc = subprocess.run(
            [ffmpeg, "-hide_banner", "-i", str(filepath), "-af", "volumedetect", "-f", "null", "-"],
            capture_output=True, text=True,
        )
        volume_report = (proc.stderr or "")[-1200:]
        if "mean_volume: -inf" in volume_report:
            raise RuntimeError("Audio quality gate failed: audio appears to be silent.")
    return {
        "duration_seconds": round(duration, 3), "file_size_bytes": filepath.stat().st_size,
        "non_silent_check": "passed" if volume_report else "not_available",
        "volume_report": volume_report, "text_character_count": len(expected_text),
    }


def synthesize_scene_audio(
    storyboard: StoryboardOutput,
    audio_dir: Path,
    provider: Literal["gtts", "elevenlabs"] = "gtts",
    voice_id: str = DEFAULT_ELEVENLABS_VOICE_ID,
    model_id: str = DEFAULT_ELEVENLABS_MODEL_ID,
    fallback_to_gtts: bool = True,
    scene_indices: list[int] | None = None,
    existing_manifest: list[dict] | None = None,
    checkpoint_callback: Callable[[list[dict]], None] | None = None,
) -> list[dict]:
    """Synthesize selected scenes and durably publish the manifest after each completed scene."""
    audio_dir.mkdir(parents=True, exist_ok=True)
    selected = set(scene_indices) if scene_indices is not None else {scene.scene_index for scene in storyboard.scenes}
    manifest_by_scene = {item["scene_index"]: item for item in (existing_manifest or [])}
    client = None
    if provider == "elevenlabs" and ELEVENLABS_API_KEY:
        client = ElevenLabs(api_key=ELEVENLABS_API_KEY)
    elif provider == "elevenlabs" and not fallback_to_gtts:
        raise ValueError("ELEVENLABS_API_KEY is not set.")

    for position, scene in enumerate(storyboard.scenes, start=1):
        if scene.scene_index not in selected:
            continue
        print(f"[TTS] Scene {position}/{len(storyboard.scenes)}: synthesizing narration.", flush=True)
        filepath = audio_dir / f"scene_{scene.scene_index:02d}.mp3"
        original_text = scene.narration_script
        tts_text, pronunciation_changes = normalize_pronunciation(original_text)
        actual_provider, word_timestamps = provider, []
        alignment_method = "estimated_character_weight"
        if provider == "elevenlabs" and client is not None:
            try:
                word_timestamps = _save_with_elevenlabs(client, tts_text, filepath, voice_id, model_id)
                alignment_method = "elevenlabs_character_alignment" if word_timestamps else "estimated_character_weight"
            except Exception:
                if not fallback_to_gtts:
                    raise
                actual_provider = "gtts_fallback"
                _save_with_gtts(tts_text, filepath)
        else:
            actual_provider = "gtts" if provider == "gtts" else "gtts_fallback"
            _save_with_gtts(tts_text, filepath)

        quality = validate_audio_file(filepath, tts_text)
        if not word_timestamps:
            word_timestamps = _estimated_word_alignment(tts_text, quality["duration_seconds"])
        manifest_by_scene[scene.scene_index] = {
            "scene_index": scene.scene_index, "scene_title": scene.scene_title,
            "audio_path": str(filepath.resolve()), "provider": actual_provider,
            "voice_id": voice_id if actual_provider == "elevenlabs" else None,
            "model_id": model_id if actual_provider == "elevenlabs" else None,
            "original_text": original_text, "tts_text": tts_text,
            "pronunciation_changes": pronunciation_changes, "duration_seconds": quality["duration_seconds"],
            "word_timestamps": word_timestamps, "alignment_method": alignment_method,
            "audio_quality": quality,
        }
        if checkpoint_callback:
            ordered_manifest = [
                manifest_by_scene[item.scene_index]
                for item in storyboard.scenes if item.scene_index in manifest_by_scene
            ]
            checkpoint_callback(ordered_manifest)
        print(f"[TTS] Scene {position}/{len(storyboard.scenes)}: saved ({actual_provider}, {quality['duration_seconds']:.2f}s).", flush=True)

    return [
        manifest_by_scene[scene.scene_index]
        for scene in storyboard.scenes if scene.scene_index in manifest_by_scene
    ]


def regenerate_scene_audio(storyboard: StoryboardOutput, audio_dir: Path, scene_index: int, **kwargs) -> list[dict]:
    return synthesize_scene_audio(storyboard, audio_dir, scene_indices=[scene_index], **kwargs)
