import json

from backend.schemas.storyboard_schema import VisualTheme
from backend.services.checkpoints import CheckpointStore
from backend.services.tts import normalize_pronunciation, _estimated_word_alignment


def test_fixed_visual_theme_defaults():
    theme = VisualTheme(data_structure_metaphor="Array cells in a single row.")
    assert theme.background_hex == "#000000"
    assert theme.data_structure_hex == "#FFFFFF"
    assert theme.dry_run_current_hex == "#FACC15"
    assert theme.dry_run_correct_hex == "#22C55E"
    assert theme.dry_run_error_hex == "#EF4444"


def test_theme_rejects_palette_drift():
    import pytest
    with pytest.raises(ValueError):
        VisualTheme(background_hex="#101010", data_structure_metaphor="Array cells.")


def test_pronunciation_normalization_preserves_source():
    original = "The algorithm takes O(N) time and O(1) space."
    normalized, changes = normalize_pronunciation(original)
    assert original.startswith("The algorithm")
    assert "order N" in normalized
    assert "order one" in normalized
    assert len(changes) >= 2


def test_estimated_word_timestamps_are_monotonic():
    timestamps = _estimated_word_alignment("move slow pointer one step", 3.0)
    assert timestamps[0]["start"] == 0
    assert timestamps[-1]["end"] == 3.0
    assert all(left["end"] <= right["start"] for left, right in zip(timestamps, timestamps[1:]))


def test_checkpoint_artifacts_are_versioned(tmp_path):
    store = CheckpointStore(tmp_path / "run", "run", 142, "python")
    store.save_json("solver", {"approaches": []}, "solver")
    store.save_json("solver", {"approaches": [{"name": "updated"}]}, "solver")
    assert store.load_json("solver")["approaches"][0]["name"] == "updated"
    manifest = json.loads((tmp_path / "run" / "artifact_manifest.json").read_text())
    versions = [item["version"] for item in manifest["artifacts"] if item["name"] == "solver"]
    assert versions == [1, 2]
