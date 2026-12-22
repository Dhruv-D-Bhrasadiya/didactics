import os
from pathlib import Path
from typing import Literal

from elevenlabs.client import ElevenLabs
from gtts import gTTS
from mutagen.mp3 import MP3

from backend.schemas.storyboard_schema import StoryboardOutput
from backend.configs import ELEVENLABS_API_KEY, DEFAULT_ELEVENLABS_VOICE_ID, DEFAULT_ELEVENLABS_MODEL_ID


def _save_with_gtts(text: str, filepath: Path) -> None:
    tts = gTTS(text=text, lang="en", slow=False)
    tts.save(str(filepath))


def _save_with_elevenlabs(
    client: ElevenLabs,
    text: str,
    filepath: Path,
    voice_id: str,
    model_id: str,
) -> None:
    audio_stream = client.text_to_speech.convert(
        text=text,
        voice_id=voice_id,
        model_id=model_id,
        output_format="mp3_44100_128",
    )
    with open(filepath, "wb") as f:
        for chunk in audio_stream:
            if chunk:
                f.write(chunk)


def synthesize_scene_audio(
    storyboard: StoryboardOutput,
    audio_dir: Path,
    provider: Literal["gtts", "elevenlabs"] = "gtts",
    voice_id: str = DEFAULT_ELEVENLABS_VOICE_ID,
    model_id: str = DEFAULT_ELEVENLABS_MODEL_ID,
    fallback_to_gtts: bool = False,
) -> list[dict]:
    audio_dir.mkdir(parents=True, exist_ok=True)
    audio_manifest = []

    client = None
    if provider == "elevenlabs":
        if not ELEVENLABS_API_KEY:
            raise ValueError("ELEVENLABS_API_KEY is not set.")
        client = ElevenLabs(api_key=ELEVENLABS_API_KEY)

    for scene in storyboard.scenes:
        filename = f"scene_{scene.scene_index:02d}.mp3"
        filepath = audio_dir / filename

        if provider == "elevenlabs":
            try:
                _save_with_elevenlabs(
                    client=client,
                    text=scene.narration_script,
                    filepath=filepath,
                    voice_id=voice_id,
                    model_id=model_id,
                )
            except Exception:
                if not fallback_to_gtts:
                    raise
                _save_with_gtts(scene.narration_script, filepath)
        elif provider == "gtts":
            _save_with_gtts(scene.narration_script, filepath)
        else:
            raise ValueError(f"Unsupported TTS provider: {provider}")

        audio_info = MP3(str(filepath))
        duration = round(audio_info.info.length, 2)

        audio_manifest.append({
            "scene_index": scene.scene_index,
            "scene_title": scene.scene_title,
            "audio_path": str(filepath.resolve()),
            "duration_seconds": duration,
        })

    return audio_manifest
