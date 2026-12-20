from pathlib import Path
from gtts import gTTS
from mutagen.mp3 import MP3
from schemas import StoryboardOutput


def synthesize_scene_audio(storyboard: StoryboardOutput, audio_dir: Path) -> list[dict]:
    audio_dir.mkdir(parents=True, exist_ok=True)
    audio_manifest = []

    for scene in storyboard.scenes:
        filename = f"scene_{scene.scene_index:02d}.mp3"
        filepath = audio_dir / filename

        tts = gTTS(text=scene.narration_script, lang="en", slow=False)
        tts.save(str(filepath))

        audio_info = MP3(str(filepath))
        duration = round(audio_info.info.length, 2)

        audio_manifest.append({
            "scene_index": scene.scene_index,
            "scene_title": scene.scene_title,
            "audio_path": str(filepath.resolve()),
            "duration_seconds": duration,
        })

    return audio_manifest
