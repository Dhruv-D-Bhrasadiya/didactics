from pydantic import BaseModel, Field, model_validator

from backend.schemas.teaching_schema import TeachingAccuracyCheck, TeachingStageName


class PedagogyBeatOutline(BaseModel):
    """High-level story beat planned before narration prose is written."""
    beat_label: str = Field(description="Short title for this teaching beat.")
    key_point: str = Field(description="Core idea or state transition taught in this beat.")
    visual_cue: str = Field(default="", description="Suggested visual focus for the Visual Director.")
    trace_reference: str = Field(default="", description="Reference to verified example/edge-case/trace step.")


class PedagogySection(BaseModel):
    """Instructional plan for one canonical lesson stage (without raw voice-over prose)."""
    stage: TeachingStageName = Field(description="One stage in the canonical lesson sequence.")
    pedagogical_objective: str = Field(description="Observable learner outcome after this stage.")
    prerequisites: list[str] = Field(default_factory=list, description="Concepts required before this stage.")
    key_invariant: str = Field(default="", description="Algorithmic fact that must remain true.")
    likely_misconception: str = Field(default="", description="Plausible novice misunderstanding relevant to this algorithm.")
    misconception_correction: str = Field(default="", description="Correction grounded in source or trace counterexample.")
    transition_from_previous: str = Field(default="", description="Why this stage/optimization is needed and what trade-off changes.")
    prediction_prompt: str = Field(default="", description="Short pause-and-predict question, or empty when not useful.")
    prediction_answer: str = Field(default="", description="Correct answer and reasoning, or empty when no prompt is present.")
    story_beats: list[PedagogyBeatOutline] = Field(
        default_factory=list,
        description="Ordered teaching beats guiding the Script Writer and Visual Director.",
    )
    target_duration_seconds: float = Field(default=20.0, description="Rough spoken pacing budget for this stage.")

    @model_validator(mode="after")
    def validate_pairs(self):
        if bool(self.prediction_prompt) != bool(self.prediction_answer):
            raise ValueError("prediction_prompt and prediction_answer must both be present or both be empty.")
        if self.likely_misconception and not self.misconception_correction:
            raise ValueError("A misconception requires a correction.")
        return self


class PedagogyPlanOutput(BaseModel):
    """Output of the Pedagogy / Story Planner Agent."""
    lesson_title: str = Field(description="Clear student-facing lesson title.")
    learning_arc_summary: str = Field(description="One-paragraph overview of the brute-force to optimal story arc.")
    sections: list[PedagogySection] = Field(
        description="Ordered canonical lesson stages; omit intermediate only when no intermediate solver approach exists."
    )
    accuracy_check: TeachingAccuracyCheck = Field(
        description="Source- and trace-grounded accuracy and coverage self-check."
    )

    @model_validator(mode="after")
    def validate_order_and_accuracy(self):
        order = [item.value for item in TeachingStageName]
        names = [item.stage.value for item in self.sections]
        if len(names) != len(set(names)) or names != sorted(names, key=order.index):
            raise ValueError("Pedagogy stages must be unique and follow canonical order.")
        if self.accuracy_check.unsupported_claims:
            raise ValueError("Resolve unsupported claims before returning PedagogyPlanOutput.")
        return self
