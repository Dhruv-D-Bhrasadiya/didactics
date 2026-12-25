from pydantic import BaseModel, Field


class SceneAnimationOutput(BaseModel):
    """Single structured response containing both the scene plan and its implementation."""
    scene_index: int = Field(description="1-based storyboard scene index.")
    method_name: str = Field(description="Exact generated method name, for example scene_01.")
    layout_notes: str = Field(description="Concrete screen layout, positions, sizes, and collision-avoidance decisions.")
    component_choices: list[str] = Field(description="Reusable Manim helpers selected for this scene.")
    animation_sequence: list[str] = Field(description="Ordered visual actions mapped to the storyboard beats.")
    audio_sync_notes: str = Field(description="How measured word timestamps control animation timing.")
    python_method: str = Field(description="Complete Python method for this scene only; no imports or Scene subclass.")
    used_components: list[str] = Field(description="Reusable helper names actually used in the method.")
    preflight_notes: list[str] = Field(description="Potential runtime, clipping, overlap, readability, and timing risks.")
