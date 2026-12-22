from pydantic import BaseModel, Field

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