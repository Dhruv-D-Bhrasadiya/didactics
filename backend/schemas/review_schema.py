from typing import Literal
from pydantic import BaseModel, Field, model_validator


class ReviewEvidence(BaseModel):
    artifact: str = Field(description="Evidence source: storyboard, source, render_log, frame, audio, timing, or automated_check.")
    location: str = Field(description="Scene, beat, timestamp, path, or source line.")
    observed: str = Field(description="What the evidence demonstrates; do not claim unperformed media inspection.")


class ReviewIssue(BaseModel):
    severity: Literal["critical", "major", "minor", "info"] = Field(description="Impact; critical blocks approval.")
    category: Literal[
        "algorithm_correctness",
        "pedagogy",
        "visual",
        "audio",
        "synchronization",
        "render",
        "code",
        "accessibility",
    ] = Field(description="Primary quality dimension.")
    scene_index: int | None = Field(default=None, description="Affected scene, or null for global.")
    description: str = Field(description="Specific defect and why it matters.")
    fix_suggestion: str = Field(description="Minimal actionable correction.")
    evidence: list[ReviewEvidence] = Field(description="One or more concrete evidence items supporting the finding.")

    @model_validator(mode="after")
    def evidence_required(self):
        if not self.evidence:
            raise ValueError("Every review issue must include concrete evidence.")
        return self


class RepairTicket(BaseModel):
    """Actionable per-scene repair ticket emitted by the Vision QA Critic."""
    scene_index: int | None = Field(default=None, description="1-based scene index, or null for global.")
    timestamp_seconds: float | None = Field(default=None, description="Observed timestamp in seconds.")
    severity: Literal["critical", "major", "minor"] = Field(description="Ticket urgency.")
    route_to: Literal["animator", "audio", "storyboard", "script_writer", "solver", "none"] = Field(
        description="Which pipeline stage should execute the targeted repair."
    )
    defect: str = Field(description="Concrete defect observed in frame, audio, log, or contract.")
    expected: str = Field(description="Expected correct visual/audio/algorithmic behavior.")
    acceptance_check: str = Field(description="Objective check confirming the repair succeeded.")


class AnimationReviewOutput(BaseModel):
    algorithm_correctness: int = Field(description="Factual correctness against problem and solver artifacts, scored from 0 to 10.")
    pedagogical_quality: int = Field(description="Objectives, misconceptions, transitions, and dry-run clarity, scored from 0 to 10.")
    animation_quality: int = Field(description="Visual clarity and layout based on source/render/frame evidence, scored from 0 to 10.")
    audio_quality: int = Field(description="Audio quality based on audio validation, not duration alone, scored from 0 to 10.")
    sync_quality: int = Field(description="Measured word-to-beat synchronization and AV drift, scored from 0 to 10.")
    issues: list[ReviewIssue] = Field(default_factory=list, description="Evidence-backed review findings.")
    repair_tickets: list[RepairTicket] = Field(
        default_factory=list,
        description="Targeted repair tickets routing each defect to the responsible stage and scene.",
    )
    critical_failures: list[str] = Field(default_factory=list, description="Hard blockers; any entry prevents approval.")
    rendered_frames_reviewed: int = Field(default=0, description="Number of sampled rendered frames actually supplied to and reviewed by this agent.")
    approved: bool = Field(description="True only if no critical/major issues or hard failures remain, required checks pass, and all applicable scores are at least 7.")
