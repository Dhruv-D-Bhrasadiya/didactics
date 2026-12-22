from typing import Literal
from pydantic import BaseModel, Field, field_validator, model_validator


class VisualTheme(BaseModel):
    background_hex: str = Field(default="#000000")
    panel_surface_hex: str = Field(default="#161B22")
    primary_accent_hex: str = Field(default="#38BDF8", description="Primary pointer / focus (slow / curr)")
    secondary_accent_hex: str = Field(default="#FB923C", description="Secondary pointer / walker (fast / check)")
    tertiary_accent_hex: str = Field(default="#A78BFA", description="Third pointer / auxiliary set (entry / visited)")
    valid_highlight_hex: str = Field(default="#34D399", description="Confirmed / cycle entry / optimal match")
    invalid_highlight_hex: str = Field(default="#F87171", description="Bottleneck / failed check / null dead-end")
    data_structure_metaphor: str = Field(
        description="Consistent node/cell geometry, spacing, and outer pointer track rules reused across every scene"
    )


class VisualElement(BaseModel):
    element_id: str = Field(description="Unique snake_case ID, e.g., 'linked_list_main', 'ptr_slow'")
    element_type: Literal[
        "text", "code_block", "array_pointer", "linked_list", "tree_node", "grid", "hash_set", "complexity_badge", "arrow"
    ]
    zone: Literal["title_bar", "left_canvas", "right_code_panel", "bottom_banner"]
    content: str = Field(description="Exact node values, labels, or complexity strings from Solver/Teaching data")
    anchor_position: str = Field(
        description="Explicit Manim placement or track, e.g., 'x=-3.2, y=0.4', 'ABOVE node n0 (y=1.15)'"
    )


class AnimationBeat(BaseModel):
    beat_index: int = Field(description="1-based beat index within this scene")
    narration_segment: str = Field(description="1-2 natural conversational sentences (~10-22 words) synced to this beat")
    target_seconds: float = Field(description="Speaking duration in seconds (~word_count / 2.2, typically 3.5 to 7.5)")
    visual_action: str = Field(description="Explicit Manim animations referencing element_ids")
    active_code_lines: list[int] = Field(description="1-based line numbers in code_lines to highlight during this beat")
    state_display: str = Field(description="Exact live variable/result pill text at y=-2.22 during this beat")

    @field_validator("narration_segment")
    @classmethod
    def no_raw_code_symbols(cls, v: str) -> str:
        for sym in ("!=", "==", "->"):
            if sym in v:
                raise ValueError(f"Do not put raw operator '{sym}' in spoken narration_segment.")
        return v.strip()


class ScenePlan(BaseModel):
    scene_index: int = Field(description="1-based sequential scene identifier")
    teaching_stages_covered: list[str] = Field(
        description="Exact stage name(s) from TeachingOutput.sections covered in this scene, e.g. ['1. Problem Explanation']"
    )
    scene_title: str = Field(description="Concise scene header (<= 55 chars)")
    scene_goal: str = Field(description="One-sentence pedagogical takeaway for this scene")
    visual_elements: list[VisualElement]
    pointer_stacking_plan: str = Field(
        description="Explicit rule for how co-located pointers offset vertically/horizontally without overlapping"
    )
    code_panel_title: str = Field(description="Header for right code panel, e.g., 'Java | Optimal Floyd O(1) Space'")
    code_lines: list[str] = Field(description="4 to 9 non-empty, indented code lines (<= 44 chars per line)")
    bottom_banner_text: str = Field(description="Concise 1-line insight or Big-O summary for y=-3.35 (<= 75 chars)")
    beats: list[AnimationBeat] = Field(description="3 to 5 sequential visual beats synced 1-to-1 with narration")
    narration_script: str = Field(description="Exact space-joined concatenation of all beats[i].narration_segment")
    screen_cleanup: Literal["keep_all", "clear_canvas_keep_code", "fade_out_previous", "clear_board"]

    @field_validator("code_lines")
    @classmethod
    def validate_code_lines(cls, lines: list[str]) -> list[str]:
        if not (4 <= len(lines) <= 9):
            raise ValueError(f"code_lines must have 4 to 9 lines, got {len(lines)}.")
        for idx, line in enumerate(lines, 1):
            if not line.strip():
                raise ValueError(f"Line {idx} in code_lines cannot be empty.")
            if len(line) > 44:
                raise ValueError(f"Line {idx} exceeds 44 chars ({len(line)} chars): {line}")
        return lines

    @model_validator(mode="after")
    def sync_narration_and_code_indices(self) -> "ScenePlan":
        if not (3 <= len(self.beats) <= 5):
            raise ValueError(f"Scene {self.scene_index} must have 3 to 5 beats, got {len(self.beats)}.")
        self.narration_script = " ".join(b.narration_segment.strip() for b in self.beats)
        max_line = len(self.code_lines)
        for beat in self.beats:
            for ln in beat.active_code_lines:
                if ln < 1 or ln > max_line:
                    raise ValueError(f"Beat {beat.beat_index} references invalid code line {ln} (max {max_line}).")
        return self


class StoryboardOutput(BaseModel):
    video_title: str
    visual_theme: VisualTheme
    scenes: list[ScenePlan] = Field(description="10 to 12 sequential scenes covering all TeachingOutput stages")
