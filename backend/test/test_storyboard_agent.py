import pytest
from backend.schemas.storyboard_schema import AnimationBeat, ScenePlan


def test_storyboard_requires_algorithmic_state_change():
    with pytest.raises(ValueError):
        ScenePlan(
            scene_index=1,
            teaching_stages_covered=["1. Problem Explanation"],
            scene_title="Problem",
            scene_goal="Understand the input.",
            visual_elements=[],
            pointer_stacking_plan="No pointers overlap.",
            code_panel_title="Python",
            code_language="Python",
            code_lines=[],
            bottom_banner_text="Understand the input.",
            beats=[
                AnimationBeat(beat_index=1, narration_segment="Look at the input.", target_seconds=1,
                    algorithm_state_before="input", algorithm_state_after="input", state_change="",
                    visual_action="FadeIn title", state_display="Input"),
                AnimationBeat(beat_index=2, narration_segment="Now inspect the values.", target_seconds=1,
                    algorithm_state_before="input", algorithm_state_after="input",
                    state_change="Inspect the input values.", visual_action="FadeIn array",
                    state_display="Input values"),
            ],
            narration_script="Look at the input. Now inspect the values.",
            screen_cleanup="clear_board",
        )
