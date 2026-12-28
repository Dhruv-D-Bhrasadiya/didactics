from pydantic import BaseModel

from backend.agents.pedagogy_agent import run_pedagogy_agent
from backend.agents.script_writer_agent import compose_teaching_output, run_script_writer_agent
from backend.schemas.teaching_schema import TeachingOutput


def run_teaching_agent(
    problem: str,
    solver_output: BaseModel,
    tracer_report: BaseModel | None = None,
) -> TeachingOutput:
    """Compatibility wrapper running the split Pedagogy Planner -> Script Writer stages."""
    pedagogy = run_pedagogy_agent(problem, solver_output, tracer_report=tracer_report)
    script = run_script_writer_agent(pedagogy, solver_output)
    return compose_teaching_output(pedagogy, script)
