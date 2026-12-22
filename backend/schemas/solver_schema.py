from pydantic import BaseModel, Field
from typing import Union, List, Dict, Any, Literal

class ApproachSolution(BaseModel):
    approach_tier: Literal["Brute Force", "Intermediate Optimization", "Optimal Solution"]
    approach_name: str
    code: str = Field(description="Complete, clean, multi-line formatted and runnable solution code")
    time_complexity: str = Field(description="Big-O time complexity, e.g., O(N)")
    space_complexity: str = Field(description="Big-O space complexity, e.g., O(1)")


class EdgeCase(BaseModel):
    Example_number: int = Field(
        description=(
            "Sequential integer ID for the generated test case, incrementing directly from the last example provided in the problem description."
        )
    )
    Input: str = Field(
        description=(
            "Serialized input arguments formatted identically to the 'Input' syntax shown in the problem's examples, including any hidden test-harness metadata parameters. Values must strictly obey all stated constraints and target boundary or corner conditions (such as empty inputs, minimum/maximum sizes, extreme values, duplicates, or structural edge cases like self-loops and disconnected components)."
        )
    )
    Output: Union[str, int, float, bool, List[Any], Dict[str, Any], None] = Field(
        description=(
            "Exact expected return value or serialized test-harness output corresponding to the generated Input, strictly matching the data type, structure, and formatting conventions demonstrated in the problem's examples."
        )
    )
    Explanation: str = Field(
        description=(
            "Step-by-step logical justification explaining which constraint or edge case is being tested and how the input leads to the expected output according to the problem rules."
        )
    )

class SolverOutput(BaseModel):
    approaches: list[ApproachSolution] = Field(
        description="Ordered list: Brute Force, 0 to 2 intermediate optimized approaches, and Final Optimal Solution"
    )
    edge_cases: list[EdgeCase] = Field(
        description="Extra edge cases that are not considered in the input examples"
    )