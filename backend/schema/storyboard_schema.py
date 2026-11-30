
from typing import Any, Literal, Optional
from pydantic import BaseModel, Field


# ==================================================
# 1. GLOBAL VISUAL CONFIGURATION
# ==================================================

class VisualTheme(BaseModel):
    theme_name: str = "dark"

    background_color: str = "#101114"
    primary_color: str = "#FFFFFF"
    secondary_color: str = "#A1A1AA"
    accent_color: str = "#C6F432"
    success_color: str = "#22C55E"
    error_color: str = "#EF4444"
    highlight_color: str = "#F59E0B"

    font_family: str = "sans-serif"
    code_font_family: str = "monospace"


class StoryboardConfig(BaseModel):
    aspect_ratio: Literal["16:9", "9:16", "1:1"] = "16:9"
    resolution: Literal["720p", "1080p", "1440p"] = "1080p"
    fps: int = 30

    theme: VisualTheme = Field(default_factory=VisualTheme)

    narration_enabled: bool = True
    show_code: bool = True
    show_complexity: bool = True


# ==================================================
# 2. VISUAL ELEMENTS
# ==================================================

class VisualElement(BaseModel):
    element_id: str = Field(
        description="Unique ID for this visual element within the storyboard."
    )

    component_type: Literal[
        "title",
        "text",
        "code_block",
        "array",
        "array_cell",
        "pointer",
        "linked_list",
        "linked_list_node",
        "hash_map",
        "hash_map_entry",
        "stack",
        "queue",
        "tree",
        "tree_node",
        "graph",
        "graph_node",
        "edge",
        "variable_panel",
        "table",
        "comparison_panel",
        "complexity_chart",
        "recursion_tree",
        "number_line",
        "custom"
    ]

    label: Optional[str] = None

    content: dict[str, Any] = Field(
        default_factory=dict,
        description="Component-specific data, such as array values, node IDs, edges, or code."
    )

    position: Optional[Literal[
        "top",
        "bottom",
        "left",
        "right",
        "center",
        "top_left",
        "top_right",
        "bottom_left",
        "bottom_right"
    ]] = None

    style: dict[str, Any] = Field(
        default_factory=dict,
        description="Visual styling properties such as colors, sizes, and emphasis."
    )

    persistent: bool = Field(
        default=True,
        description="Whether this element should remain visible across scene transitions."
    )


# ==================================================
# 3. ANIMATION ACTIONS
# ==================================================

class AnimationAction(BaseModel):
    action_id: str

    action_type: Literal[
        "create",
        "remove",
        "highlight",
        "unhighlight",
        "move",
        "transform",
        "update_value",
        "update_pointer",
        "insert",
        "delete",
        "compare",
        "swap",
        "connect",
        "disconnect",
        "show",
        "hide",
        "write",
        "fade_in",
        "fade_out",
        "indicate",
        "wait",
        "custom"
    ]

    target_element_ids: list[str] = Field(
        description="IDs of the elements affected by this action."
    )

    source_element_id: Optional[str] = None
    destination_element_id: Optional[str] = None

    parameters: dict[str, Any] = Field(
        default_factory=dict,
        description="Action-specific parameters, such as new values, colors, or movement destinations."
    )

    duration_seconds: float = Field(
        default=0.5,
        ge=0
    )

    narration_text: Optional[str] = None

    trace_step_ids: list[str] = Field(
        default_factory=list,
        description="Execution trace steps that justify this visual action."
    )

    depends_on: list[str] = Field(
        default_factory=list,
        description="Action IDs that must finish before this action begins."
    )


# ==================================================
# 4. NARRATION
# ==================================================

class NarrationSegment(BaseModel):
    narration_id: str

    text: str = Field(
        description="Natural teacher-style narration for this scene."
    )

    related_trace_step_ids: list[str] = Field(
        default_factory=list
    )

    related_action_ids: list[str] = Field(
        default_factory=list
    )

    delivery_style: Literal[
        "normal",
        "emphasis",
        "slow",
        "question",
        "conclusion"
    ] = "normal"

    pause_after_seconds: float = 0.0


# ==================================================
# 5. STORYBOARD SCENES
# ==================================================

class StoryboardScene(BaseModel):
    scene_id: str

    scene_title: str

    scene_type: Literal[
        "introduction",
        "concept",
        "problem_explanation",
        "example",
        "intuition",
        "approach_introduction",
        "code_explanation",
        "dry_run",
        "complexity",
        "comparison",
        "conclusion",
        "transition",
        "custom"
    ]

    learning_objective: str = Field(
        description="What the student should understand after watching this scene."
    )

    explanation: str = Field(
        description="The educational purpose and content of the scene."
    )

    duration_estimate_seconds: float = Field(
        gt=0
    )

    visual_elements: list[VisualElement] = Field(
        default_factory=list
    )

    animation_actions: list[AnimationAction] = Field(
        default_factory=list
    )

    narration_segments: list[NarrationSegment] = Field(
        default_factory=list
    )

    source_trace_step_ids: list[str] = Field(
        default_factory=list
    )

    source_code_line_numbers: list[int] = Field(
        default_factory=list
    )

    previous_scene_id: Optional[str] = None
    next_scene_id: Optional[str] = None

    transition_in: Literal[
        "none",
        "fade",
        "slide_left",
        "slide_right",
        "zoom",
        "transform"
    ] = "fade"

    transition_out: Literal[
        "none",
        "fade",
        "slide_left",
        "slide_right",
        "zoom",
        "transform"
    ] = "fade"


# ==================================================
# 6. COMPLETE STORYBOARD
# ==================================================

class StoryboardSchema(BaseModel):
    storyboard_id: str

    problem_title: str

    programming_language: str

    storyboard_objective: str = Field(
        description="Overall learning outcome of the animated lesson."
    )

    config: StoryboardConfig

    scenes: list[StoryboardScene] = Field(
        description="All scenes in their exact playback order."
    )

    total_duration_estimate_seconds: float

    global_visual_elements: list[VisualElement] = Field(
        default_factory=list,
        description="Elements shared across multiple scenes, such as a persistent title or progress indicator."
    )

    animation_notes: list[str] = Field(
        default_factory=list,
        description="Important rendering instructions and consistency requirements for the AnimationEngineerAgent."
    )