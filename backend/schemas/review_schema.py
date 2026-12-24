from typing import Literal
from pydantic import BaseModel, Field

class ReviewEvidence(BaseModel):
    artifact: str = Field(description="Evidence source: storyboard, source, render_log, frame, audio, timing, or automated_check.")
    location: str = Field(description="Scene, beat, timestamp, path, or source line.")
    observed: str = Field(description="What the evidence demonstrates; do not claim unperformed media inspection.")

class ReviewIssue(BaseModel):
    severity: Literal["critical", "major", "minor", "info"] = Field(description="Impact; critical blocks approval.")
    category: Literal["algorithm_correctness", "pedagogy", "visual", "audio", "synchronization", "render", "code", "accessibility"] = Field(description="Primary quality dimension.")
    scene_index: int | None = Field(default=None, description="Affected scene, or null for global.")
    description: str = Field(description="Specific defect and why it matters.")
    fix_suggestion: str = Field(description="Minimal actionable correction.")
    evidence: list[ReviewEvidence] = Field(min_length=1, max_length=5, description="One to five concrete evidence items.")

class AnimationReviewOutput(BaseModel):
    algorithm_correctness: int = Field(ge=0, le=10, description="Factual correctness against problem and solver artifacts.")
    pedagogical_quality: int = Field(ge=0, le=10, description="Objectives, misconceptions, transitions, and dry-run clarity.")
    animation_quality: int = Field(ge=0, le=10, description="Visual clarity and layout based on source/render evidence.")
    audio_quality: int = Field(ge=0, le=10, description="Audio quality based on audio validation, not duration alone.")
    sync_quality: int = Field(ge=0, le=10, description="Measured word-to-beat synchronization.")
    issues: list[ReviewIssue] = Field(default_factory=list, max_length=30, description="Evidence-backed review findings.")
    critical_failures: list[str] = Field(default_factory=list, max_length=20, description="Hard blockers; any entry prevents approval.")
    rendered_frames_reviewed: int = Field(default=0, ge=0, le=5, description="Number of sampled rendered frames actually supplied to and reviewed by this agent.")
    approved: bool = Field(description="True only if no critical/major issues or hard failures remain, required checks pass, and all applicable scores are at least 7.")
