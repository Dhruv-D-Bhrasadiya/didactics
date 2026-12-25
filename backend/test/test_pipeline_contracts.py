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


def test_agent_checkpoint_is_one_mutable_file(tmp_path):
    run_dir = tmp_path / "run"
    store = CheckpointStore(run_dir, "run", 142, "python")
    store.save_json("solver", {"approaches": []}, "solver")
    solver_path = run_dir / "agents" / "solver.json"
    first_content = solver_path.read_text()
    store.save_json("solver", {"approaches": [{"name": "updated"}]}, "solver")
    assert store.load_json("solver")["approaches"][0]["name"] == "updated"
    assert solver_path.exists()
    assert len(list((run_dir / "agents").glob("solver*"))) == 1
    assert solver_path.read_text() != first_content
    assert not (run_dir / "artifact_manifest.json").exists()


def test_state_file_is_updated_in_place(tmp_path):
    run_dir = tmp_path / "run"
    store = CheckpointStore(run_dir, "run", 142, "python")
    store.begin_stage("solver")
    store.complete_stage("solver")
    state_path = run_dir / "run_state.json"
    state = store.state()
    assert state["last_checkpoint"] == "solver"
    assert state["stage_status"]["solver"]["status"] == "completed"
    assert len(list(run_dir.glob("*state*"))) == 1
