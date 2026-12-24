from pydantic import BaseModel, Field

class LessonContext(BaseModel):
    """Stable, versionable hand-off contract shared by the existing agents."""
    schema_version: str = Field(default="1.0", description="Version of the shared lesson representation.")
    run_id: str = Field(description="Unique pipeline run identifier.")
    problem_number: int = Field(ge=1, description="LeetCode problem number.")
    language: str = Field(description="Programming language used for the solution and code panel.")
    problem_source: str = Field(description="Path or identifier for the fetched problem artifact.")
    solver_artifact: str = Field(description="Path to the validated solver output.")
    teaching_artifact: str = Field(default="", description="Path to the teaching output.")
    storyboard_artifact: str = Field(default="", description="Path to the storyboard output.")
    audio_manifest_artifact: str = Field(default="", description="Path to the scene audio manifest.")
    animation_artifact: str = Field(default="", description="Path to the generated Manim source.")
    review_artifact: str = Field(default="", description="Path to the latest review.")
    checkpoint: str = Field(default="created", description="Last completed durable pipeline stage.")
    status: str = Field(default="running", description="Run state: running, failed, or completed.")
