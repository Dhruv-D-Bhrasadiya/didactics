from typing import Literal
from pydantic import BaseModel, Field, field_validator, model_validator

class VisualTheme(BaseModel):
    background_hex: str = Field(default="#000000", description="Fixed pitch-black background.")
    panel_surface_hex: str = Field(default="#111111", description="Near-black panel surface.")
    data_structure_hex: str = Field(default="#FFFFFF", description="Exact white for all data-structure geometry and neutral labels.")
    code_theme: str = Field(default="One Dark Pro", description="VS Code-like syntax highlighting theme used by manim-code-blocks-redux.")
    dry_run_current_hex: str = Field(default="#FACC15", description="Exact yellow for current item, active pointer, or current step.")
    dry_run_correct_hex: str = Field(default="#22C55E", description="Exact green for confirmed, visited, accepted, or correct states.")
    dry_run_error_hex: str = Field(default="#EF4444", description="Exact red for rejected, invalid, failing, or bottleneck states.")
    data_structure_metaphor: str = Field(description="Algorithm-appropriate geometry, spacing, indexing, and pointer rules.")

class VisualElement(BaseModel):
    element_id: str = Field(description="Unique stable snake_case identifier.")
    element_type: Literal["text", "code_block", "array_pointer", "linked_list", "tree_node", "grid", "hash_set", "complexity_badge", "arrow"] = Field(description="Visual primitive.")
    zone: Literal["title_bar", "left_canvas", "right_code_panel", "bottom_banner"] = Field(description="Reserved non-overlapping screen zone.")
    content: str = Field(description="Exact values, labels, code, or complexity sourced from inputs.")
    anchor_position: str = Field(description="Explicit position or relative anchor inside the selected zone.")

class AnimationBeat(BaseModel):
    beat_index: int = Field(ge=1, description="1-based beat number.")
    narration_segment: str = Field(description="One or two spoken sentences synchronized with this beat.")
    target_seconds: float = Field(gt=0, description="Estimated spoken duration; final timing uses audio alignment.")
    algorithm_state_before: str = Field(description="State immediately before the transition.")
    algorithm_state_after: str = Field(description="State immediately after the transition.")
    state_change: str = Field(description="Meaningful algorithmic state change demonstrated by this beat.")
    visual_action: str = Field(description="Specific action referencing valid element IDs.")
    active_code_lines: list[int] = Field(default_factory=list, description="1-based code lines emphasized in this beat.")
    state_display: str = Field(description="Short live readout using yellow=current, green=confirmed, red=rejected.")

    @field_validator("narration_segment")
    @classmethod
    def spoken_operators(cls, value: str) -> str:
        for symbol in ("!=", "==", "->"):
            if symbol in value:
                raise ValueError("Speak operators as words in narration.")
        return value.strip()

class ScenePlan(BaseModel):
    scene_index: int = Field(ge=1, description="Sequential 1-based scene number.")
    teaching_stages_covered: list[str] = Field(description="Exact applicable TeachingOutput stage names.")
    scene_title: str = Field(description="Short title.")
    scene_goal: str = Field(description="Observable learner takeaway.")
    visual_elements: list[VisualElement] = Field(description="Only visual elements needed for this scene.")
    pointer_stacking_plan: str = Field(description="How co-located pointers remain visually distinct.")
    code_panel_title: str = Field(description="Language and approach shown.")
    code_language: str = Field(description="Language preset supported by manim-code-blocks-redux.")
    code_lines: list[str] = Field(description="Ordered, non-empty excerpt from the solver code.")
    bottom_banner_text: str = Field(description="One concise insight or complexity statement.")
    beats: list[AnimationBeat] = Field(description="Meaningful chronological algorithm-state transitions.")
    narration_script: str = Field(description="Exact space-joined beat narration.")
    screen_cleanup: Literal["keep_all", "clear_canvas_keep_code", "fade_out_previous", "clear_board"] = Field(description="Scene hand-off behavior.")

    @field_validator("code_lines")
    @classmethod
    def validate_code(cls, lines: list[str]) -> list[str]:
        if len(lines) > 18 or any(not line.strip() for line in lines):
            raise ValueError("Code excerpt must contain at most 18 non-empty lines.")
        return lines

    @model_validator(mode="after")
    def validate_beats(self):
        if not 2 <= len(self.beats) <= 6:
            raise ValueError("Each scene needs 2 to 6 beats.")
        if any(line < 1 or line > len(self.code_lines) for beat in self.beats for line in beat.active_code_lines):
            raise ValueError("Beat references a code line outside the excerpt.")
        if self.narration_script.strip() != " ".join(b.narration_segment.strip() for b in self.beats):
            raise ValueError("narration_script must exactly join beat narration.")
        if any(not beat.state_change.strip() for beat in self.beats):
            raise ValueError("Every beat must demonstrate a meaningful state transition.")
        return self

class VisualContinuityPlan(BaseModel):
    persistent_elements: list[str] = Field(description="Objects retaining identity across scenes.")
    layout_rules: list[str] = Field(description="Stable positions, scale, and spatial rules.")
    state_carryover_rules: list[str] = Field(description="How algorithm state carries over or resets.")
    transition_rules: list[str] = Field(description="How scenes hand off without unexplained jumps.")

class VisualComplexityPlan(BaseModel):
    data_structure: str = Field(description="Visual representation and why it fits this algorithm.")
    estimated_element_budget: int = Field(ge=1, le=80, description="Maximum simultaneously visible primitive count.")
    density_strategy: str = Field(description="Truthful grouping, zooming, or windowing for large inputs.")
    motion_strategy: str = Field(description="How to keep movement legible and avoid excessive simultaneous motion.")

class StoryboardFeasibilityCheck(BaseModel):
    feasible: bool = Field(description="True only if geometry, references, and element budget are implementable.")
    issues: list[str] = Field(default_factory=list, description="Feasibility blockers.")
    simplifications: list[str] = Field(default_factory=list, description="Safe simplifications preserving algorithmic meaning.")

class StoryboardOutput(BaseModel):
    video_title: str = Field(description="Accurate lesson title.")
    visual_theme: VisualTheme = Field(description="Fixed visual system used in every scene.")
    visual_continuity: VisualContinuityPlan = Field(description="Cross-scene identity and state plan.")
    visual_complexity: VisualComplexityPlan = Field(description="Plan for keeping the chosen data structure legible.")
    feasibility_check: StoryboardFeasibilityCheck = Field(description="Check geometry, code references, beats, and continuity.")
    scenes: list[ScenePlan] = Field(description="Variable-length sequence covering all applicable teaching stages.")

    @model_validator(mode="after")
    def validate_storyboard(self):
        if not self.scenes or [s.scene_index for s in self.scenes] != list(range(1, len(self.scenes) + 1)):
            raise ValueError("Scenes must be non-empty and sequential.")
        if not self.feasibility_check.feasible or self.feasibility_check.issues:
            raise ValueError("Storyboard feasibility blockers must be resolved.")
        fixed = {"background_hex": "#000000", "data_structure_hex": "#FFFFFF", "dry_run_current_hex": "#FACC15", "dry_run_correct_hex": "#22C55E", "dry_run_error_hex": "#EF4444"}
        for key, value in fixed.items():
            if getattr(self.visual_theme, key).upper() != value:
                raise ValueError(f"{key} is fixed to {value}.")
        return self
