import pytest

from backend.agents.script_writer_agent import compose_teaching_output
from backend.schemas.pedagogy_schema import PedagogyBeatOutline, PedagogyPlanOutput, PedagogySection
from backend.schemas.script_writer_schema import ScriptWriterOutput, StageNarrationScript
from backend.schemas.teaching_schema import TeachingAccuracyCheck, TeachingStageName


def _make_pedagogy_stages(include_intermediate=False):
    stages = [s for s in TeachingStageName if include_intermediate or s != TeachingStageName.INTERMEDIATE_APPROACH]
    return [
        PedagogySection(
            stage=s,
            pedagogical_objective=f"Understand {s.value}",
            story_beats=[PedagogyBeatOutline(beat_label="Main", key_point="Key step")],
        )
        for s in stages
    ]


def test_script_writer_rejects_raw_operators():
    with pytest.raises(ValueError):
        StageNarrationScript(
            stage=TeachingStageName.BUILD_INTUITION,
            spoken_script="If left != right, we continue.",
        )


def test_compose_teaching_output_merges_pedagogy_and_script():
    ped_sections = _make_pedagogy_stages(include_intermediate=False)
    pedagogy = PedagogyPlanOutput(
        lesson_title="Two Sum",
        learning_arc_summary="From brute force pairs to hash lookup.",
        sections=ped_sections,
        accuracy_check=TeachingAccuracyCheck(
            verified_facts=["Example 1 returns [0, 1]."],
            unsupported_claims=[],
            coverage_notes="All applicable stages covered.",
        ),
    )
    script = ScriptWriterOutput(
        scripts=[
            StageNarrationScript(
                stage=sec.stage,
                spoken_script=f"Let us explore {sec.stage.value} clearly.",
            )
            for sec in ped_sections
        ]
    )
    teaching = compose_teaching_output(pedagogy, script)
    assert len(teaching.sections) == len(ped_sections)
    assert teaching.sections[0].spoken_script.startswith("Let us explore")
