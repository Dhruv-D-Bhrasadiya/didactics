from enum import Enum
from pydantic import BaseModel, Field, model_validator

class TeachingStageName(str, Enum):
    PROBLEM_EXPLANATION = "1. Problem Explanation"
    DRY_RUN_INPUT_EXAMPLES = "2. Dry Run Input Examples based on Problem Explanation"
    CONSTRAINTS_AND_COMPLEXITY = "3. Constraints & Target Complexity Explanation"
    BUILD_INTUITION = "4. Build Intuition"
    BRUTE_FORCE_CONCEPT = "5. Brute Force Approach (Concept)"
    DRY_RUN_BRUTE_FORCE = "6. Dry Run (Brute Force)"
    COMPLEXITY_BRUTE_FORCE = "7. Complexity (Brute Force)"
    INTERMEDIATE_APPROACH = "8. Intermediate Approach"
    OPTIMAL_APPROACH = "9. Optimal Approach (Concept + Algorithm Reveal)"
    DRY_RUN_OPTIMAL = "10. Dry Run (Optimal)"
    COMPLEXITY_OPTIMAL = "11. Complexity (Optimal)"

class TeachingSection(BaseModel):
    stage: TeachingStageName = Field(description="One stage in the established lesson sequence.")
    pedagogical_objective: str = Field(description="Observable learner outcome after this stage.")
    prerequisites: list[str] = Field(default_factory=list, max_length=10, description="Concepts required before this stage.")
    spoken_script: str = Field(description="Natural spoken explanation ready for voice synthesis.")
    key_invariant: str = Field(default="", description="Algorithmic fact that must remain true.")
    likely_misconception: str = Field(default="", description="Plausible novice misunderstanding relevant to this algorithm.")
    misconception_correction: str = Field(default="", description="Correction with a reason or source-grounded counterexample.")
    transition_from_previous: str = Field(default="", description="Why this stage or next approach is needed and what trade-off changes.")
    prediction_prompt: str = Field(default="", description="Short pause-and-predict question, or empty when not useful.")
    prediction_answer: str = Field(default="", description="Correct answer and reasoning, or empty when no prompt is present.")

    @model_validator(mode="after")
    def validate_pairs(self):
        if bool(self.prediction_prompt) != bool(self.prediction_answer):
            raise ValueError("prediction_prompt and prediction_answer must both be present or both be empty.")
        if self.likely_misconception and not self.misconception_correction:
            raise ValueError("A misconception requires a correction.")
        return self

class TeachingAccuracyCheck(BaseModel):
    verified_facts: list[str] = Field(default_factory=list, max_length=40, description="Problem constraints, examples, code behavior, and complexity claims checked against source artifacts.")
    unsupported_claims: list[str] = Field(default_factory=list, max_length=20, description="Unverified claims; must be empty.")
    coverage_notes: str = Field(description="Coverage of applicable stages, approaches, examples, and edge cases.")

class TeachingOutput(BaseModel):
    sections: list[TeachingSection] = Field(min_length=1, max_length=11, description="Ordered canonical lesson stages; omit intermediate only when no intermediate solver approach exists.")
    accuracy_check: TeachingAccuracyCheck = Field(description="Source-grounded accuracy and coverage self-check.")

    @model_validator(mode="after")
    def validate_order_and_accuracy(self):
        order = [item.value for item in TeachingStageName]
        names = [item.stage.value for item in self.sections]
        if len(names) != len(set(names)) or names != sorted(names, key=order.index):
            raise ValueError("Teaching stages must be unique and follow canonical order.")
        if self.accuracy_check.unsupported_claims:
            raise ValueError("Resolve unsupported claims before returning TeachingOutput.")
        return self
