from typing import Literal
from pydantic import BaseModel, Field

class ApproachSolution(BaseModel):
    approach_tier: Literal["Brute Force", "Intermediate Optimization", "Optimal Solution"] = Field(description="Position of this approach in the optimization progression.")
    approach_name: str = Field(description="Standard, recognizable algorithm or data-structure name.")
    code: str = Field(description="Complete, runnable solution code in the supplied language and template.")
    time_complexity: str = Field(description="Worst-case time complexity in Big-O notation, with variables defined when needed.")
    space_complexity: str = Field(description="Auxiliary space complexity in Big-O notation, excluding the input itself.")

class EdgeCase(BaseModel):
    Example_number: int = Field(description="Sequential example identifier after the examples in the original problem.")
    Input: str = Field(description="Input serialized using the problem's exact input convention.")
    Output: str = Field(description="Expected output serialized as JSON or the problem's exact display format.")
    Explanation: str = Field(description="Source-grounded explanation of the boundary condition and expected result.")

class SolverOutput(BaseModel):
    approaches: list[ApproachSolution] = Field(description="Ordered progression: brute force, zero to two intermediate approaches, then optimal.")
    edge_cases: list[EdgeCase] = Field(description="Additional valid edge cases not already covered by the problem examples.")
