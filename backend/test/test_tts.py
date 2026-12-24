from backend.services.tts import normalize_pronunciation, _estimated_word_alignment


def test_tts_pronunciation_normalization():
    spoken, changes = normalize_pronunciation("O(N) time and O(1) space.")
    assert "order N" in spoken
    assert "order one" in spoken
    assert len(changes) == 2


def test_gtts_estimated_word_alignment_has_word_boundaries():
    aligned = _estimated_word_alignment("one two three", 3.0)
    assert len(aligned) == 3
    assert aligned[0]["start"] == 0.0
    assert aligned[-1]["end"] == 3.0
