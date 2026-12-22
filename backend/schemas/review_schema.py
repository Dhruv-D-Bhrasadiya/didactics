from pydantic import BaseModel, Field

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