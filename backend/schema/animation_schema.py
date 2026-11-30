
from typing import Literal
from pydantic import BaseModel, Field


class AnimationError(BaseModel):
    """Details of an error encountered during animation generation."""

    error_type: str = Field(
        description="Error category, such as SyntaxError, NameError, ManimError, TimeoutError."
    )

    message: str = Field(
        description="Clear description of the error."
    )

    source_file: str | None = Field(
        default=None,
        description="Source file where the error occurred."
    )

    line_number: int | None = Field(
        default=None,
        description="Source code line associated with the error, if known."
    )

    resolution: str | None = Field(
        default=None,
        description="How the error was resolved, or why it remains unresolved."
    )


class RenderAttempt(BaseModel):
    """Record of one attempt to render a Manim scene."""

    attempt_number: int = Field(
        ge=1,
        description="Sequential render attempt number."
    )

    status: Literal["success", "failed", "timeout"] = Field(
        description="Outcome of this render attempt."
    )

    error: AnimationError | None = Field(
        default=None,
        description="Error information if the attempt failed."
    )

    debug_action: str | None = Field(
        default=None,
        description="What the agent inspected or changed before the next attempt."
    )


class SceneAnimationResult(BaseModel):
    """Animation generation and rendering result for one storyboard scene."""

    scene_id: str = Field(
        description="Unique ID of the corresponding storyboard scene."
    )

    scene_title: str = Field(
        description="Title of the storyboard scene."
    )

    scene_type: str = Field(
        description="Type of storyboard scene, such as dry_run, introduction, or complexity."
    )

    source_file: str = Field(
        description="Relative path of the generated Manim Python file."
    )

    manim_class: str = Field(
        description="Name of the generated Manim Scene class."
    )

    status: Literal["success", "failed", "skipped"] = Field(
        description="Final status of this scene."
    )

    attempts: list[RenderAttempt] = Field(
        default_factory=list,
        description="Chronological render attempts for this scene."
    )

    output_video_path: str | None = Field(
        default=None,
        description="Exact rendered video path, only if confirmed by tool output."
    )

    media_directory: str | None = Field(
        default=None,
        description="Media directory reported by the render tool."
    )

    generated_files: list[str] = Field(
        default_factory=list,
        description="Supporting files generated for this scene."
    )

    notes: list[str] = Field(
        default_factory=list,
        description="Important implementation details or unresolved limitations."
    )


class AnimationSchema(BaseModel):
    """Final structured report produced by the Animation Engineer."""

    run_id: str = Field(
        description="ID of the animation generation run."
    )

    status: Literal[
        "completed",
        "partially_completed",
        "failed"
    ] = Field(
        description="Overall result of the animation generation workflow."
    )

    total_scenes: int = Field(
        ge=0,
        description="Total number of storyboard scenes received."
    )

    successful_scenes: int = Field(
        ge=0,
        description="Number of scenes rendered successfully."
    )

    failed_scenes: int = Field(
        ge=0,
        description="Number of scenes that failed rendering."
    )

    scene_results: list[SceneAnimationResult] = Field(
        default_factory=list,
        description="Results for each storyboard scene."
    )

    workspace_files: list[str] = Field(
        default_factory=list,
        description="Important files present in the animation workspace."
    )

    summary: str = Field(
        description="Concise summary of the animation generation process."
    )

    unresolved_issues: list[str] = Field(
        default_factory=list,
        description="Issues that remain unresolved after debugging."
    )
