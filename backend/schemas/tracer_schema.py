from typing import Any, Literal
from pydantic import BaseModel, Field


SupportedTracerLanguage = Literal["python", "java", "c", "c++"]


class TraceStep(BaseModel):
    """Single bounded execution snapshot captured during deterministic tracing."""
    step_index: int = Field(description="1-based trace snapshot index.")
    event: str = Field(description="Execution event type (e.g. line, call, return).")
    line_no: int = Field(description="1-based line number inside the solution code.")
    function: str = Field(description="Active function or method name.")
    locals_snapshot: dict[str, str] = Field(
        default_factory=dict,
        description="Compact stringified local variable state at this step.",
    )


class CaseVerificationResult(BaseModel):
    """Deterministic execution result for a single test case against one approach."""
    case_id: str = Field(description="Stable test case identifier, e.g. example_1 or edge_3.")
    source: Literal["problem_example", "solver_edge_case"] = Field(
        description="Where this test case originated."
    )
    input_raw: str = Field(description="Original LeetCode-formatted input string.")
    expected_raw: str = Field(description="Expected output string from problem or solver.")
    actual_raw: str = Field(default="", description="Actual serialized output produced by execution.")
    passed: bool = Field(description="True only when actual output matches expected output.")
    status: Literal[
        "passed",
        "wrong_answer",
        "compile_error",
        "runtime_error",
        "timeout",
        "parse_error",
        "unsupported",
    ] = Field(description="Deterministic execution outcome.")
    runtime_ms: float = Field(default=0.0, description="Wall-clock execution time in milliseconds.")
    error_message: str = Field(default="", description="Compiler, runtime, timeout, or mismatch diagnostic.")
    stdout: str = Field(default="", description="Captured stdout excerpt.")
    trace_steps: list[TraceStep] = Field(
        default_factory=list,
        description="Bounded deterministic trace snapshots (captured on representative cases).",
    )


class ApproachVerificationResult(BaseModel):
    """Aggregated deterministic verification result for one solver approach."""
    approach_index: int = Field(description="0-based index into SolverOutput.approaches.")
    approach_tier: str = Field(description="Tier name from SolverOutput.")
    approach_name: str = Field(description="Approach name from SolverOutput.")
    language: str = Field(description="Programming language executed.")
    compile_ok: bool = Field(default=True, description="False if compilation failed.")
    compile_error: str = Field(default="", description="Compiler stderr when compile_ok is False.")
    passed_examples: int = Field(default=0)
    total_examples: int = Field(default=0)
    passed_edge_cases: int = Field(default=0)
    total_edge_cases: int = Field(default=0)
    all_passed: bool = Field(default=False, description="True if every runnable test case passed.")
    case_results: list[CaseVerificationResult] = Field(default_factory=list)


class TracerReport(BaseModel):
    """Top-level report saved by the deterministic tracer sandbox."""
    problem_number: int = Field(description="LeetCode problem number.")
    language: str = Field(description="Target programming language.")
    sandbox_available: bool = Field(
        default=True,
        description="False if required compiler/runtime binary is missing from host.",
    )
    all_passed: bool = Field(
        default=False,
        description="True when all approaches compile and pass all examples and edge cases.",
    )
    examples_verified: bool = Field(default=False)
    edge_cases_verified: bool = Field(default=False)
    unsupported_reason: str = Field(default="")
    approaches: list[ApproachVerificationResult] = Field(default_factory=list)
    summary: str = Field(default="")

    def to_solver_feedback(self, max_chars: int = 3500) -> str:
        """Compact diagnostic text fed back to SolverAgent on verification failure."""
        lines = [
            f"Deterministic tracer failed ({self.language}): {self.summary}",
            "Fix the failing solution code and/or inaccurate solver-generated edge cases.",
        ]
        for app in self.approaches:
            if app.all_passed:
                continue
            lines.append(
                f"\n- Approach [{app.approach_index}] {app.approach_tier}: {app.approach_name}"
            )
            if not app.compile_ok:
                lines.append(f"  Compile error: {app.compile_error[:800]}")
                continue
            for case in app.case_results:
                if case.passed:
                    continue
                lines.append(
                    f"  * {case.case_id} ({case.source}) [{case.status}]: "
                    f"input={case.input_raw!r} expected={case.expected_raw!r} "
                    f"actual={case.actual_raw!r} error={case.error_message[:300]}"
                )
        text = "\n".join(lines)
        return text[:max_chars]

    def sample_trace_summary(self, max_steps: int = 25) -> list[dict[str, Any]]:
        """Extract representative deterministic trace steps for teaching/storyboard grounding."""
        for app in reversed(self.approaches):
            if not app.all_passed:
                continue
            for case in app.case_results:
                if case.trace_steps:
                    return [
                        step.model_dump() for step in case.trace_steps[:max_steps]
                    ]
        return []
