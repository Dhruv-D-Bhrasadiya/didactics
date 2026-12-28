import json
from pydantic import BaseModel
from langchain_core.prompts import ChatPromptTemplate

from backend.agents.llm_factory import invoke_structured
from backend.schemas.pedagogy_schema import PedagogyPlanOutput
from backend.schemas.teaching_schema import TeachingStageName
from backend.services.load_prompt import load_prompt


def validate_pedagogy_plan(result: PedagogyPlanOutput, solver_output: BaseModel) -> None:
    has_intermediate = any(
        item.approach_tier == "Intermediate Optimization" for item in solver_output.approaches
    )
    expected = [
        stage for stage in TeachingStageName
        if has_intermediate or stage != TeachingStageName.INTERMEDIATE_APPROACH
    ]
    actual = [section.stage for section in result.sections]
    if actual != expected:
        missing = [s.value for s in expected if s not in actual]
        extra = [s.value for s in actual if s not in expected]
        raise ValueError(
            f"Pedagogy stage coverage mismatch. Missing={missing}; unexpected={extra}."
        )
    if result.accuracy_check.unsupported_claims:
        raise ValueError("Pedagogy accuracy check found unsupported claims.")
    if not result.accuracy_check.verified_facts:
        raise ValueError("Pedagogy accuracy check must include source-verified facts.")


def run_pedagogy_agent(
    problem: str,
    solver_output: BaseModel,
    tracer_report: BaseModel | None = None,
    feedback: str = "",
    max_retries: int = 2,
) -> PedagogyPlanOutput:
    """Design the canonical instructional plan grounded in problem, solver, and deterministic trace."""
    prompt = ChatPromptTemplate.from_messages([
        ("system", load_prompt("pedagogy_prompt.md")),
        (
            "human",
            "Fetched LeetCode Problem:\n{problem}\n\n"
            "SolverOutput:\n{solver_output}\n\n"
            "Deterministic Tracer Report:\n{tracer_report}{feedback_block}",
        ),
    ])
    tracer_json = tracer_report.model_dump_json(indent=2) if tracer_report else "Not available."
    if hasattr(tracer_report, "sample_trace_summary"):
        sample_steps = tracer_report.sample_trace_summary(max_steps=25)
        if sample_steps:
            tracer_json += "\n\nRepresentative Trace Steps:\n" + json.dumps(sample_steps, indent=2)

    base_inputs = {
        "problem": problem,
        "solver_output": solver_output.model_dump_json(indent=2),
        "tracer_report": tracer_json,
    }
    current_feedback = feedback
    last_error: Exception | None = None

    for _ in range(max_retries + 1):
        feedback_block = f"\n\nValidation Feedback (FIX THIS):\n{current_feedback}" if current_feedback else ""
        result = invoke_structured(
            prompt,
            PedagogyPlanOutput,
            {**base_inputs, "feedback_block": feedback_block},
            agent_name="pedagogy_planner",
            temperature=0.15,
        )
        try:
            validate_pedagogy_plan(result, solver_output)
            return result
        except ValueError as exc:
            last_error = exc
            current_feedback = str(exc)

    raise last_error or ValueError("Pedagogy planning failed validation.")
