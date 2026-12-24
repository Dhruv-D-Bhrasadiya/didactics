from pydantic import BaseModel, Field

class SceneAnimationPlan(BaseModel):
    scene_index: int = Field(ge=1, description="Scene index being planned.")
    method_name: str = Field(description="Unique Python method name such as scene_01.")
    layout_notes: str = Field(description="Object placement, bounding boxes, and collision-avoidance plan.")
    component_choices: list[str] = Field(description="Reusable backend.assets.manim_components helpers to use.")
    animation_sequence: list[str] = Field(description="Ordered implementation steps corresponding to storyboard beats.")
    audio_sync_notes: str = Field(description="How word-level timestamps control animation and narration.")

class SceneCodeOutput(BaseModel):
    scene_index: int = Field(ge=1, description="Must match the requested scene.")
    method_name: str = Field(description="Must match SceneAnimationPlan.method_name.")
    python_method: str = Field(description="Complete Python method definition for this scene only; no imports or Scene class.")
    used_components: list[str] = Field(description="Reusable component names actually used.")
    preflight_notes: list[str] = Field(description="Potential runtime, layout, timing, or asset risks.")

class SceneTimingPlan(BaseModel):
    scene_index: int = Field(ge=1, description="Storyboard scene index.")
    audio_duration_seconds: float = Field(gt=0, description="Measured audio duration.")
    fade_out_seconds: float = Field(default=0.5, ge=0, description="Scene cleanup time.")
    beat_run_times: list[float] = Field(description="Animation time budget per beat, derived from aligned word timestamps when available.")

class ManimScriptOutput(BaseModel):
    timing_plan: list[SceneTimingPlan] = Field(description="One timing entry for every generated scene.")
    layout_verification_notes: str = Field(description="Summary of deterministic preflight and layout checks.")
    python_code: str = Field(description="Complete runnable Manim script defining LeetCodeExplanation(Scene).")
