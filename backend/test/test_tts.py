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
    monkeypatch.setattr(tts, "_save_with_gtts", lambda text, path: path.write_bytes(b"x" * 700))
    monkeypatch.setattr(tts, "validate_audio_file", lambda path, text: {
        "duration_seconds": 2.0, "file_size_bytes": path.stat().st_size,
        "non_silent_check": "not_available", "volume_report": "", "text_character_count": len(text),
    })
    checkpoints = []
    result = tts.synthesize_scene_audio(
        storyboard, tmp_path, provider="gtts",
        checkpoint_callback=lambda manifest: checkpoints.append(list(manifest)),
    )
    assert [len(item) for item in checkpoints] == [1, 2]
    assert len(result) == 2
