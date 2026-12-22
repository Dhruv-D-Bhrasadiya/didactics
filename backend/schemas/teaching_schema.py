from enum import Enum
from pydantic import BaseModel, Field

class TeachingStageName(str, Enum):
    PROBLEM_EXPLANATION = "1. Problem Explanation"
    DRY_RUN_INPUT_EXAMPLES = "2. Dry Run Input Examples based on Problem Explanation"
    CONSTRAINTS_AND_COMPLEXITY = "3. Constraints & Target Complexity Explaination"
    BUILD_INTUITION = "4. Build Intuition"
    BRUTE_FORCE_CONCEPT = "5. Brute Force Approach (Concept)"
    DRY_RUN_BRUTE_FORCE = "6. Dry Run (Brute Force)"
    COMPLEXITY_BRUTE_FORCE = "7. Complexity (Brute Force)"
    INTERMEDIATE_APPROACH = "8. Intermediate Approach"
    OPTIMAL_APPROACH = "9. Optimal Approach (Concept + Algorithm Reveal)"
    DRY_RUN_OPTIMAL = "10. Dry Run (Optimal)"
    COMPLEXITY_OPTIMAL = "11. Complexity (Optimal)"


class TeachingSection(BaseModel):
    stage: TeachingStageName
    spoken_script: str = Field(description="Human-like board explanation for this specific teaching stage")


class TeachingOutput(BaseModel):
    sections: list[TeachingSection] = Field(
        description="Ordered list following the exact 11-step teaching sequence (omit stage 8 if no intermediate approach exists)"
    )