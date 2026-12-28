from langchain_core.prompts import ChatPromptTemplate
from backend.schemas.solver_schema import SolverOutput
from backend.agents.llm_factory import invoke_structured
from backend.services.load_prompt import load_prompt


def run_solver_agent(
    problem: str,
    language: str,
    verification_feedback: str = "",
    previous_solution: SolverOutput | None = None,
) -> SolverOutput:
    """Solve the problem in the target language, optionally repairing from tracer feedback."""
    feedback_block = ""
    if verification_feedback:
        prev_json = previous_solution.model_dump_json(indent=2) if previous_solution else ""
        feedback_block = (
            "\n\nDeterministic Tracer Verification Feedback (FIX ALL FAILURES):\n"
            f"{verification_feedback}\n"
            + (f"\nPrevious SolverOutput:\n{prev_json}" if prev_json else "")
        )
    prompt = ChatPromptTemplate.from_messages([
        ("system", load_prompt("solver_prompt.md")),
        ("human", "Programming language: {language}\nFetched LeetCode Problem:\n{problem}{feedback_block}"),
    ])
    return invoke_structured(
        prompt,
        SolverOutput,
        {"language": language, "problem": problem, "feedback_block": feedback_block},
        agent_name="solver",
        temperature=0.1,
    )
