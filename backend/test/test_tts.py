from types import SimpleNamespace

from backend.services import tts


def test_tts_pronunciation_normalization():
    spoken, changes = tts.normalize_pronunciation("O(N) time and O(1) space.")
    assert "order N" in spoken
    assert "order one" in spoken
    assert len(changes) == 2


def test_gtts_estimated_word_alignment_has_word_boundaries():
    aligned = tts._estimated_word_alignment("one two three", 3.0)
    assert len(aligned) == 3
    assert aligned[0]["start"] == 0.0
    assert aligned[-1]["end"] == 3.0


def test_audio_manifest_is_checkpointed_after_each_scene(monkeypatch, tmp_path):
    scenes = [
        SimpleNamespace(scene_index=index, scene_title=f"Scene {index}", narration_script=f"Say scene {index}.")
        for index in (1, 2)
    ]
    storyboard = SimpleNamespace(scenes=scenes)
    monkeypatch.setattr(tts, "_save_with_gtts", lambda text, path: (path.write_bytes(b"x" * 700), path)[1])
    monkeypatch.setattr(tts, "validate_audio_file", lambda path, text: {
        "duration_seconds": 2.0, "file_size_bytes": path.stat().st_size,
        "format": "mp3", "non_silent_check": "not_available", "volume_report": "", "text_character_count": len(text),
    })
    checkpoints = []
    result = tts.synthesize_scene_audio(
        storyboard, tmp_path, provider="gtts",
        checkpoint_callback=lambda manifest: checkpoints.append(list(manifest)),
    )
    assert [len(item) for item in checkpoints] == [1, 2]
    assert len(result) == 2


def test_openai_and_gemini_tts_providers(monkeypatch, tmp_path):
    scenes = [SimpleNamespace(scene_index=1, scene_title="Intro", narration_script="Hello world.")]
    storyboard = SimpleNamespace(scenes=scenes)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.setenv("GOOGLE_API_KEY", "AIza-test")

    monkeypatch.setattr(tts, "_save_with_openai", lambda key, text, path, voice, model: (path.write_bytes(b"o" * 700), path)[1])
    monkeypatch.setattr(tts, "_save_with_gemini", lambda key, text, path, voice, model: (path.write_bytes(b"g" * 700), path)[1])
    monkeypatch.setattr(tts, "validate_audio_file", lambda path, text: {
        "duration_seconds": 1.5, "file_size_bytes": path.stat().st_size,
        "format": "mp3", "non_silent_check": "not_available", "volume_report": "", "text_character_count": len(text),
    })

    openai_res = tts.synthesize_scene_audio(storyboard, tmp_path / "oa", provider="openai", voice_id="nova", model_id="gpt-4o-mini-tts")
    assert openai_res[0]["provider"] == "openai"
    assert openai_res[0]["voice_id"] == "nova"
    assert openai_res[0]["model_id"] == "gpt-4o-mini-tts"

    gemini_res = tts.synthesize_scene_audio(storyboard, tmp_path / "gm", provider="gemini", voice_id="Puck", model_id="gemini-2.5-flash-preview-tts")
    assert gemini_res[0]["provider"] == "gemini"
    assert gemini_res[0]["voice_id"] == "Puck"


def test_tts_falls_back_to_gtts_when_provider_fails(monkeypatch, tmp_path):
    scenes = [SimpleNamespace(scene_index=1, scene_title="Intro", narration_script="Hello fallback.")]
    storyboard = SimpleNamespace(scenes=scenes)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")

    def boom(*args, **kwargs):
        raise RuntimeError("quota exceeded")

    monkeypatch.setattr(tts, "_save_with_openai", boom)
    monkeypatch.setattr(tts, "_save_with_gtts", lambda text, path: (path.write_bytes(b"f" * 700), path)[1])
    monkeypatch.setattr(tts, "validate_audio_file", lambda path, text: {
        "duration_seconds": 1.2, "file_size_bytes": path.stat().st_size,
        "format": "mp3", "non_silent_check": "not_available", "volume_report": "", "text_character_count": len(text),
    })
    res = tts.synthesize_scene_audio(storyboard, tmp_path, provider="openai", fallback_to_gtts=True)
    assert res[0]["provider"] == "gtts_fallback"
    assert "quota exceeded" in res[0]["fallback_reason"]
