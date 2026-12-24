import pytest
from backend.schemas.teaching_schema import TeachingSection, TeachingStageName


def test_teaching_section_requires_paired_prediction_fields():
    with pytest.raises(ValueError):
        TeachingSection(stage=TeachingStageName.BUILD_INTUITION,
            pedagogical_objective="Explain the invariant.", spoken_script="The invariant is stable.",
            prediction_prompt="What happens next?")


def test_teaching_section_requires_misconception_correction():
    with pytest.raises(ValueError):
        TeachingSection(stage=TeachingStageName.BUILD_INTUITION,
            pedagogical_objective="Explain the invariant.", spoken_script="The invariant is stable.",
            likely_misconception="The pointers move at the same speed.")
