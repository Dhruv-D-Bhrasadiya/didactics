from backend.agents.review_agent import extract_repair_routes
from backend.schemas.review_schema import AnimationReviewOutput, RepairTicket
from backend.services.audio_mixer import generate_subtitles
from backend.services.quality_checks import analyze_frame_image


def test_generate_subtitles_produces_srt_and_vtt(tmp_path):
    manifest = [
        {
            "scene_index": 1,
            "duration_seconds": 2.0,
            "original_text": "Initialize the hash map.",
            "word_timestamps": [
                {"word": "Initialize", "start": 0.0, "end": 0.6},
                {"word": "the", "start": 0.6, "end": 0.8},
                {"word": "hash", "start": 0.8, "end": 1.2},
                {"word": "map.", "start": 1.2, "end": 1.8},
            ],
        }
    ]
    srt, vtt = generate_subtitles(manifest, {1: 0.0}, tmp_path, lead_in_seconds=0.25)
    assert srt.exists() and "Initialize the hash map." in srt.read_text(encoding="utf-8")
    assert vtt.exists() and vtt.read_text(encoding="utf-8").startswith("WEBVTT")


def test_extract_repair_routes_from_tickets():
    review = AnimationReviewOutput(
        algorithm_correctness=9,
        pedagogical_quality=8,
        animation_quality=5,
        audio_quality=8,
        sync_quality=6,
        repair_tickets=[
            RepairTicket(
                scene_index=2,
                timestamp_seconds=4.5,
                severity="major",
                route_to="animator",
                defect="Pointer label overlaps array border.",
                expected="Clear separation using stack_pointers.",
                acceptance_check="No overlap in scene 2 mid frame.",
            ),
            RepairTicket(
                scene_index=3,
                severity="critical",
                route_to="audio",
                defect="Scene 3 audio is silent.",
                expected="Clear audible narration.",
                acceptance_check="mean_volume > -40 dB.",
            ),
        ],
        approved=False,
    )
    routes = extract_repair_routes(review)
    assert routes["animator"] == {2}
    assert routes["audio"] == {3}


def test_analyze_frame_detects_blank_image(tmp_path):
    try:
        from PIL import Image
    except ImportError:
        return
    blank = tmp_path / "blank.jpg"
    Image.new("RGB", (320, 180), (0, 0, 0)).save(blank)
    rep = analyze_frame_image(blank)
    assert rep["analyzed"] is True
    assert rep["blank"] is True
