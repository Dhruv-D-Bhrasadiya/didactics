import base64
import json
import os
import re
import shutil
import subprocess
import threading
import wave
from pathlib import Path
from typing import Callable, Literal

from gtts import gTTS
from mutagen.mp3 import MP3

from backend.configs import (
    DEFAULT_ELEVENLABS_MODEL_ID,
    DEFAULT_ELEVENLABS_VOICE_ID,
    DEFAULT_GEMINI_TTS_MODEL,
    DEFAULT_GEMINI_TTS_VOICE,
    DEFAULT_OPENAI_TTS_MODEL,
    DEFAULT_OPENAI_TTS_VOICE,
    ELEVENLABS_API_KEY,
    GOOGLE_API_KEY,
    OPENAI_API_KEY,
)
from backend.schemas.storyboard_schema import StoryboardOutput

TTSProvider = Literal["gtts", "elevenlabs", "openai", "gemini"]
TTS_PROVIDERS: tuple[str, ...] = ("gtts", "elevenlabs", "openai", "gemini")

_MANIFEST_LOCK = threading.Lock()


def default_tts_options(provider: str) -> tuple[str | None, str | None]:
    """Return (default_model, default_voice) for a given TTS provider."""
    p = (provider or "gtts").strip().lower()
    if p == "elevenlabs":
        return DEFAULT_ELEVENLABS_MODEL_ID, DEFAULT_ELEVENLABS_VOICE_ID
    if p == "openai":
        return DEFAULT_OPENAI_TTS_MODEL, DEFAULT_OPENAI_TTS_VOICE
    if p == "gemini":
        return DEFAULT_GEMINI_TTS_MODEL, DEFAULT_GEMINI_TTS_VOICE
    return None, None


def _key_slots(prefix: str) -> list[str]:
    found: list[tuple[int, str, str]] = []
    for name, value in os.environ.items():
        if not value or (name != prefix and not name.startswith(prefix + "_")):
            continue
        suffix = name[len(prefix):].lstrip("_")
        order = 1 if suffix == "" else (int(suffix) if suffix.isdigit() else 10**6)
        found.append((order, name, value))
    found.sort(key=lambda item: (item[0], item[1]))
    return [value for _, _, value in found]


def normalize_pronunciation(text: str) -> tuple[str, list[dict]]:
    replacements = {
        "O(N^2)": "order N squared",
        "O(N)": "order N",
        "O(1)": "order one",
        "O(log N)": "order log N",
        "O(N log N)": "order N log N",
        "DFS": "depth first search",
        "BFS": "breadth first search",
        "DP": "dynamic programming",
        "API": "A P I",
        "SQL": "sequel",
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


def _save_with_gtts(text: str, filepath: Path) -> Path:
    gTTS(text=text, lang="en", slow=False).save(str(filepath))
    return filepath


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


def _save_with_elevenlabs(client, text: str, filepath: Path, voice_id: str, model_id: str) -> tuple[Path, list[dict]]:
    response = client.text_to_speech.convert_with_timestamps(
        text=text,
        voice_id=voice_id,
        model_id=model_id,
        output_format="mp3_44100_128",
    )
    audio_b64 = getattr(response, "audio_base_64", None) or getattr(response, "audio_base64", None)
    alignment = getattr(response, "alignment", None) or getattr(response, "normalized_alignment", None)
    if isinstance(response, dict):
        audio_b64 = response.get("audio_base_64") or response.get("audio_base64") or audio_b64
        alignment = response.get("alignment") or response.get("normalized_alignment") or alignment
    if not audio_b64:
        raise RuntimeError("ElevenLabs timestamp response did not include audio_base_64.")
    filepath.write_bytes(base64.b64decode(audio_b64))
    if alignment is None:
        return filepath, []
    if not isinstance(alignment, dict):
        alignment = alignment.model_dump() if hasattr(alignment, "model_dump") else vars(alignment)
    return filepath, _character_alignment_to_words(text, alignment)


def _save_with_openai(api_key: str, text: str, filepath: Path, voice: str, model: str) -> Path:
    try:
        from openai import OpenAI
    except ImportError as exc:
        raise RuntimeError("openai package is not installed. Run `pip install openai`.") from exc

    client = OpenAI(api_key=api_key)
    response = client.audio.speech.create(
        model=model,
        voice=voice,
        input=text,
        response_format="mp3",
    )
    if hasattr(response, "write_to_file"):
        response.write_to_file(str(filepath))
    elif hasattr(response, "stream_to_file"):
        response.stream_to_file(str(filepath))
    elif hasattr(response, "content"):
        filepath.write_bytes(response.content)
    else:
        filepath.write_bytes(response.read())
    return filepath


def _pcm_to_wav_bytes(pcm_bytes: bytes, sample_rate: int = 24000, channels: int = 1, sampwidth: int = 2) -> bytes:
    import io
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(channels)
        wf.setsampwidth(sampwidth)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm_bytes)
    return buf.getvalue()


def _wav_to_mp3_if_possible(wav_path: Path, mp3_path: Path) -> Path:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        return wav_path
    proc = subprocess.run(
        [
            ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
            "-i", str(wav_path),
            "-codec:a", "libmp3lame", "-qscale:a", "2",
            str(mp3_path),
        ],
        capture_output=True,
        text=True,
    )
    if proc.returncode == 0 and mp3_path.exists() and mp3_path.stat().st_size > 512:
        try:
            wav_path.unlink(missing_ok=True)
        except OSError:
            pass
        return mp3_path
    return wav_path


def _extract_gemini_audio_bytes(response) -> tuple[bytes, str]:
    candidates = getattr(response, "candidates", None) or []
    for cand in candidates:
        content = getattr(cand, "content", None)
        parts = getattr(content, "parts", None) or []
        for part in parts:
            inline = getattr(part, "inline_data", None)
            if inline is None:
                continue
            data = getattr(inline, "data", None)
            mime = str(getattr(inline, "mime_type", "") or "audio/L16;rate=24000")
            if isinstance(data, str):
                data = base64.b64decode(data)
            if data:
                return bytes(data), mime
    raise RuntimeError("Gemini TTS response did not include inline audio bytes.")


def _save_with_gemini(api_key: str, text: str, filepath: Path, voice: str, model: str) -> Path:
    try:
        from google import genai
        from google.genai import types
    except ImportError as exc:
        raise RuntimeError(
            "google-genai package is not installed. Run `pip install google-genai`."
        ) from exc

    client = genai.Client(api_key=api_key)
    response = client.models.generate_content(
        model=model,
        contents=text,
        config=types.GenerateContentConfig(
            response_modalities=["AUDIO"],
            speech_config=types.SpeechConfig(
                voice_config=types.VoiceConfig(
                    prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=voice)
                )
            ),
        ),
    )
    audio_bytes, mime = _extract_gemini_audio_bytes(response)
    mime_lower = mime.lower()
    if "mp3" in mime_lower or "mpeg" in mime_lower:
        filepath.write_bytes(audio_bytes)
        return filepath

    wav_path = filepath.with_suffix(".wav")
    if "wav" in mime_lower or audio_bytes[:4] == b"RIFF":
        wav_path.write_bytes(audio_bytes)
    else:
        rate_match = re.search(r"rate=(\d+)", mime_lower)
        sample_rate = int(rate_match.group(1)) if rate_match else 24000
        wav_path.write_bytes(_pcm_to_wav_bytes(audio_bytes, sample_rate=sample_rate))
    return _wav_to_mp3_if_possible(wav_path, filepath)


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
    if filepath.suffix.lower() == ".wav":
        with wave.open(str(filepath), "rb") as wf:
            frames = wf.getnframes()
            rate = wf.getframerate()
            duration = frames / float(rate) if rate else 0.0
    else:
        info = MP3(str(filepath))
        duration = float(info.info.length)
    if duration <= 0.15:
        raise RuntimeError(f"Audio quality gate failed: implausible duration {duration:.2f}s.")
    ffmpeg = shutil.which("ffmpeg")
    volume_report = ""
    if ffmpeg:
        proc = subprocess.run(
            [ffmpeg, "-hide_banner", "-i", str(filepath), "-af", "volumedetect", "-f", "null", "-"],
            capture_output=True,
            text=True,
        )
        volume_report = (proc.stderr or "")[-1200:]
        if "mean_volume: -inf" in volume_report:
            raise RuntimeError("Audio quality gate failed: audio appears to be silent.")
    return {
        "duration_seconds": round(duration, 3),
        "file_size_bytes": filepath.stat().st_size,
        "format": filepath.suffix.lstrip(".").lower(),
        "non_silent_check": "passed" if volume_report else "not_available",
        "volume_report": volume_report,
        "text_character_count": len(expected_text),
    }


def synthesize_scene_audio(
    storyboard: StoryboardOutput,
    audio_dir: Path,
    provider: TTSProvider = "gtts",
    voice_id: str | None = None,
    model_id: str | None = None,
    fallback_to_gtts: bool = True,
    scene_indices: list[int] | None = None,
    existing_manifest: list[dict] | None = None,
    checkpoint_callback: Callable[[list[dict]], None] | None = None,
) -> list[dict]:
    """Synthesize selected scenes with gTTS, ElevenLabs, OpenAI, or Gemini TTS."""
    audio_dir = Path(audio_dir)
    audio_dir.mkdir(parents=True, exist_ok=True)
    provider_norm = (provider or "gtts").strip().lower()
    if provider_norm not in TTS_PROVIDERS:
        raise ValueError(f"Unsupported TTS provider '{provider}'. Choose from: {', '.join(TTS_PROVIDERS)}.")

    default_model, default_voice = default_tts_options(provider_norm)
    resolved_model = model_id or default_model
    resolved_voice = voice_id or default_voice

    selected = set(scene_indices) if scene_indices is not None else {scene.scene_index for scene in storyboard.scenes}
    manifest_by_scene = {item["scene_index"]: item for item in (existing_manifest or [])}

    elevenlabs_client = None
    elevenlabs_key = os.getenv("ELEVENLABS_API_KEY", ELEVENLABS_API_KEY)
    if provider_norm == "elevenlabs":
        if elevenlabs_key:
            try:
                from elevenlabs.client import ElevenLabs
                elevenlabs_client = ElevenLabs(api_key=elevenlabs_key)
            except ImportError as exc:
                if not fallback_to_gtts:
                    raise RuntimeError("elevenlabs package is not installed.") from exc
        elif not fallback_to_gtts:
            raise ValueError("ELEVENLABS_API_KEY is not set.")

    openai_keys = _key_slots("OPENAI_API_KEY")
    if not openai_keys and OPENAI_API_KEY:
        openai_keys = [OPENAI_API_KEY]
    if provider_norm == "openai" and not openai_keys and not fallback_to_gtts:
        raise ValueError("OPENAI_API_KEY is not set for OpenAI TTS.")

    gemini_keys = _key_slots("GOOGLE_API_KEY")
    if not gemini_keys and GOOGLE_API_KEY:
        gemini_keys = [GOOGLE_API_KEY]
    if provider_norm == "gemini" and not gemini_keys and not fallback_to_gtts:
        raise ValueError("GOOGLE_API_KEY is not set for Gemini TTS.")

    for position, scene in enumerate(storyboard.scenes, start=1):
        if scene.scene_index not in selected:
            continue
        print(f"[TTS] Scene {position}/{len(storyboard.scenes)}: synthesizing narration ({provider_norm}).", flush=True)
        filepath = audio_dir / f"scene_{scene.scene_index:02d}.mp3"
        original_text = scene.narration_script
        tts_text, pronunciation_changes = normalize_pronunciation(original_text)
        actual_provider = provider_norm
        word_timestamps: list[dict] = []
        alignment_method = "estimated_character_weight"
        actual_path = filepath
        fallback_reason = ""

        try:
            if provider_norm == "elevenlabs":
                if elevenlabs_client is None:
                    raise RuntimeError("ElevenLabs client unavailable.")
                actual_path, word_timestamps = _save_with_elevenlabs(
                    elevenlabs_client, tts_text, filepath, resolved_voice or "", resolved_model or ""
                )
                alignment_method = "elevenlabs_character_alignment" if word_timestamps else "estimated_character_weight"
            elif provider_norm == "openai":
                if not openai_keys:
                    raise RuntimeError("OPENAI_API_KEY not configured.")
                last_exc: Exception | None = None
                for key in openai_keys:
                    try:
                        actual_path = _save_with_openai(
                            key, tts_text, filepath, resolved_voice or DEFAULT_OPENAI_TTS_VOICE,
                            resolved_model or DEFAULT_OPENAI_TTS_MODEL,
                        )
                        last_exc = None
                        break
                    except Exception as exc:
                        last_exc = exc
                if last_exc is not None:
                    raise last_exc
            elif provider_norm == "gemini":
                if not gemini_keys:
                    raise RuntimeError("GOOGLE_API_KEY not configured.")
                last_exc = None
                for key in gemini_keys:
                    try:
                        actual_path = _save_with_gemini(
                            key, tts_text, filepath, resolved_voice or DEFAULT_GEMINI_TTS_VOICE,
                            resolved_model or DEFAULT_GEMINI_TTS_MODEL,
                        )
                        last_exc = None
                        break
                    except Exception as exc:
                        last_exc = exc
                if last_exc is not None:
                    raise last_exc
            else:
                actual_path = _save_with_gtts(tts_text, filepath)
        except Exception as exc:
            if not fallback_to_gtts or provider_norm == "gtts":
                raise
            fallback_reason = str(exc)[:300]
            actual_provider = "gtts_fallback"
            actual_path = _save_with_gtts(tts_text, filepath)

        quality = validate_audio_file(actual_path, tts_text)
        if not word_timestamps:
            word_timestamps = _estimated_word_alignment(tts_text, quality["duration_seconds"])

        used_primary = actual_provider == provider_norm and provider_norm != "gtts"
        entry = {
            "scene_index": scene.scene_index,
            "scene_title": scene.scene_title,
            "audio_path": str(actual_path.resolve()),
            "requested_provider": provider_norm,
            "provider": actual_provider,
            "voice_id": resolved_voice if used_primary else None,
            "model_id": resolved_model if used_primary else None,
            "fallback_reason": fallback_reason,
            "original_text": original_text,
            "tts_text": tts_text,
            "pronunciation_changes": pronunciation_changes,
            "duration_seconds": quality["duration_seconds"],
            "word_timestamps": word_timestamps,
            "alignment_method": alignment_method,
            "audio_quality": quality,
        }
        with _MANIFEST_LOCK:
            manifest_by_scene[scene.scene_index] = entry
            ordered_manifest = [
                manifest_by_scene[item.scene_index]
                for item in storyboard.scenes if item.scene_index in manifest_by_scene
            ]
            if checkpoint_callback:
                checkpoint_callback(ordered_manifest)
        print(
            f"[TTS] Scene {position}/{len(storyboard.scenes)}: saved "
            f"({actual_provider}, {quality['duration_seconds']:.2f}s).",
            flush=True,
        )

    return [
        manifest_by_scene[scene.scene_index]
        for scene in storyboard.scenes if scene.scene_index in manifest_by_scene
    ]


def regenerate_scene_audio(storyboard: StoryboardOutput, audio_dir: Path, scene_index: int, **kwargs) -> list[dict]:
    return synthesize_scene_audio(storyboard, audio_dir, scene_indices=[scene_index], **kwargs)
