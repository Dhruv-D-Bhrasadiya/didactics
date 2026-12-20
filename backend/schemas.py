from enum import Enum
from typing import Any, Literal
from pydantic import BaseModel, Field


# ==========================================
# 1. SOLVER SCHEMA (Kept from your Python)
# ==========================================
class DryRunStep(BaseModel):
    step_number: int
    state_description: str = Field(description="Exact state of pointers, variables, and data structures at this step")
    action_taken: str = Field(description="What operation occurred in this step")


class ExampleDryRun(BaseModel):
    example_label: str = Field(description="e.g., 'LeetCode Example 1' or 'Edge Case: Single Node No Cycle'")
    input_data: str
    expected_output: str
    steps: list[DryRunStep]
    final_result_verified: str


class ApproachSolution(BaseModel):
    approach_tier: Literal["Brute Force", "Intermediate Optimization", "Optimal Solution"]
    approach_name: str
    core_invariant: str = Field(description="Concise 1-2 sentence statement of the core invariant or key observation")
    intuition_and_logic: str = Field(description="Detailed explanation of how this approach works and improves over previous ones")
    code: str = Field(description="Complete, clean, multi-line formatted and runnable solution code")
    code_walkthrough: str = Field(description="Line-by-line or block-by-block explanation of the code")
    time_complexity: str = Field(description="Big-O time complexity, e.g., O(N)")
    time_complexity_explanation: str = Field(description="Step-by-step derivation of time complexity")
    space_complexity: str = Field(description="Big-O space complexity, e.g., O(1)")
    space_complexity_explanation: str = Field(description="Step-by-step explanation of auxiliary memory usage")
    dry_runs: list[ExampleDryRun] = Field(description="Execution traces for fetched examples PLUS custom edge cases")


class SolverOutput(BaseModel):
    problem_number: int
    problem_title: str
    language: str
    question_explanation: str = Field(description="Plain-English breakdown of inputs, outputs, and rules")
    basic_intuition: str = Field(description="Simple, beginner-friendly core intuition before diving into code")
    visual_example_summary: str = Field(description="Compact primary example and 1 tricky edge case suited for animation")
    approaches: list[ApproachSolution] = Field(
        description="Ordered list: Brute Force, 0 to 2 intermediate optimized approaches, and Final Optimal Solution"
    )


# ==========================================
# 2. TEST CASE SCHEMA (Kept from your Python)
# ==========================================
class GeneratedTestCase(BaseModel):
    case_name: str
    source_example_number: int | None = Field(
        default=None,
        description="1-based fetched example number, or null for a generated edge case",
    )
    arguments: list[Any] = Field(description="JSON-compatible positional arguments for the LeetCode method")
    expected_output: Any = Field(description="Exact expected return value")
    explanation: str = Field(description="Reason behind the expected output")


class ValidationProgram(BaseModel):
    approach_index: int = Field(description="1-based index into SolverOutput.approaches")
    source_code: str = Field(description="Complete standalone program that runs every generated test case")


class TestCaseOutput(BaseModel):
    test_cases: list[GeneratedTestCase]
    validation_programs: list[ValidationProgram]


# ==========================================
# 3. TEACHING SCHEMA (Restored 11-Step Order)
# ==========================================
class TeachingStageName(str, Enum):
    PROBLEM_EXPLANATION = "1. Problem Explanation"
    DRY_RUN_INPUT_EXAMPLES = "2. Dry Run Input Examples"
    CONSTRAINTS_AND_COMPLEXITY = "3. Constraints & Target Complexity"
    BUILD_INTUITION = "4. Build Intuition"
    BRUTE_FORCE_CONCEPT = "5. Brute Force Approach (Concept)"
    DRY_RUN_BRUTE_FORCE = "6. Dry Run (Brute Force)"
    COMPLEXITY_BRUTE_FORCE = "7. Complexity (Brute Force)"
    INTERMEDIATE_APPROACH = "8. Intermediate Approach"
    OPTIMAL_APPROACH = "9. Optimal Approach (Concept + Algorithm Reveal)"
    DRY_RUN_OPTIMAL = "10. Dry Run (Optimal)"
    COMPLEXITY_OPTIMAL = "11. Complexity (Optimal)"


class TeachingSection(BaseModel):
    stage: TeachingStageName
    spoken_script: str = Field(description="Human-like board explanation for this specific teaching stage")


class TeachingScriptOutput(BaseModel):
    sections: list[TeachingSection] = Field(
        description="Ordered list following the exact 11-step teaching sequence (omit stage 8 if no intermediate approach exists)"
    )


# ==========================================
# 4. STORYBOARD SCHEMA (Merged Canvas + Beats)
# ==========================================
class VisualTheme(BaseModel):
    background_hex: str = Field(default="#0D1117")
    panel_surface_hex: str = Field(default="#161B22")
    primary_accent_hex: str = Field(default="#38BDF8")
    secondary_accent_hex: str = Field(default="#FB923C")
    valid_highlight_hex: str = Field(default="#34D399")
    invalid_highlight_hex: str = Field(default="#F87171")
    data_structure_metaphor: str = Field(description="Consistent visual style reused across every scene")


class VisualElement(BaseModel):
    element_id: str = Field(description="Unique identifier to track/update this Mobject across beats, e.g., 'main_array', 'ptr_slow'")
    element_type: Literal["text", "code_block", "array_pointer", "linked_list", "tree_node", "grid", "complexity_badge", "arrow"]
    zone: Literal["title_bar", "left_canvas", "right_code_panel", "bottom_banner"]
    content: str = Field(description="Exact values, pointer label, or text from Solver/Test JSON so Manim never hallucinates")


class AnimationBeat(BaseModel):
    beat_index: int = Field(description="1-based beat index within this scene")
    narration_segment: str = Field(description="1-2 natural spoken sentences (~10-20 words) synced to this beat")
    target_seconds: float = Field(description="Estimated speaking duration in seconds (~word_count / 2.2)")
    visual_action: str = Field(description="Exact Manim animation occurring during this beat referencing element_ids")
    active_code_lines: list[int] = Field(description="1-based line numbers in code_lines to highlight during this beat")
    state_display: str = Field(description="Exact live variables/result tray text shown during this beat")


class ScenePlan(BaseModel):
    scene_index: int = Field(description="1-based sequential scene identifier")
    teaching_stage: TeachingStageName = Field(description="Maps directly back to the Teaching Schema stage")
    scene_title: str
    scene_goal: str = Field(description="One-sentence pedagogical takeaway for this scene")
    visual_elements: list[VisualElement] = Field(description="Explicit inventory of assets rendered on screen in this scene")
    visual_description: str = Field(description="Spatial layout across Title (y=3.35), Left Canvas (x in [-6.5, 0.25]), Right Code Panel (x in [0.6, 6.55]), and Bottom Bar (y=-3.35)")
    pointer_and_label_layout: str = Field(description="Exact non-overlapping positions for all pointers, index labels, arrows, and badges")
    code_panel_title: str = Field(description="Header label for right code panel, e.g. 'Java | Optimal O(1) Space'")
    code_lines: list[str] = Field(description="4 to 9 non-empty, properly indented code lines (<= 44 chars per line)")
    bottom_banner_text: str = Field(description="Concise 1-line insight or Big-O summary for the bottom pill bar at y=-3.35")
    beats: list[AnimationBeat] = Field(description="3 to 5 sequential visual beats synced 1-to-1 with narration segments")
    narration_script: str = Field(description="Exact concatenation of all beats[i].narration_segment separated by spaces")
    screen_cleanup: Literal["keep_all", "clear_canvas_keep_code", "fade_out_previous", "clear_board"] = Field(
        description="Transition rule before the next scene starts to prevent Mobject collisions"
    )


class StoryboardOutput(BaseModel):
    video_title: str
    visual_theme: VisualTheme
    scenes: list[ScenePlan]


# ==========================================
# 5. MANIM SCRIPT SCHEMA (Kept from your Python)
# ==========================================
class SceneTimingPlan(BaseModel):
    scene_index: int
    audio_duration_seconds: float
    fade_out_seconds: float = Field(default=0.5)
    beat_run_times: list[float] = Field(
        description="Exact animation time budget per beat; sum(beat_run_times) + fade_out_seconds MUST equal audio_duration_seconds + 0.35"
    )


class ManimScriptOutput(BaseModel):
    timing_plan: list[SceneTimingPlan]
    layout_verification_notes: str = Field(description="Pre-flight check confirming zero overlap across zones")
    python_code: str = Field(description="Complete, runnable Manim Community v0.19+ script defining class LeetCodeExplanation(Scene)")


# ==========================================
# 6. REVIEW SCHEMA (Added scene_index to issues)
# ==========================================
class ReviewIssue(BaseModel):
    scene_index: int | None = Field(default=None, description="Specific scene where the issue occurs, or null if global")
    description: str
    fix_suggestion: str


class AnimationReviewOutput(BaseModel):
    animation_quality: int = Field(ge=0, le=10)
    audio_quality: int = Field(ge=0, le=10)
    sync_quality: int = Field(ge=0, le=10)
    issues: list[ReviewIssue]
    approved: bool = Field(
        description="True only when all three scores are at least 7 and no material issue remains"
    )
