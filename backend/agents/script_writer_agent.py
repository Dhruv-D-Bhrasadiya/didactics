from pydantic import BaseModel
from langchain_core.prompts import ChatPromptTemplate

from backend.agents.llm_factory import invoke_structured
from backend.schemas.pedagogy_schema import PedagogyPlanOutput
from backend.schemas.script_writer_schema import ScriptWriterOutput
from backend.schemas.teaching_schema import TeachingOutput, TeachingSection
from backend.services.load_prompt import load_prompt


def validate_script_coverage(script: ScriptWriterOutput, pedagogy: PedagogyPlanOutput) -> None:
    expected = [s.stage for s in pedagogy.sections]
    actual = [s.stage for s in script.scripts]
    if actual != expected:
        missing = [s.value for s in expected if s not in actual]
        extra = [s.value for s in actual if s not in expected]
        raise ValueError(
            f"ScriptWriter stage coverage mismatch against PedagogyPlanOutput. "
            f"Missing={missing}; unexpected={extra}."
        )


def run_script_writer_agent(
    pedagogy: PedagogyPlanOutput,
    solver_output: BaseModel,
    feedback: str = "",
    max_retries: int = 2,
) -> ScriptWriterOutput:
    """Turn an approved PedagogyPlanOutput into TTS-ready spoken narration scripts."""
    prompt = ChatPromptTemplate.from_messages([
        ("system", load_prompt("script_writer_prompt.md")),
        (
            "human",
            "Approved PedagogyPlanOutput:\n{pedagogy_json}\n\n"
            "SolverOutput (source of truth for code & complexity):\n{solver_json}{feedback_block}",
        ),
    ])
    base_inputs = {
        "pedagogy_json": pedagogy.model_dump_json(indent=2),
        "solver_json": solver_output.model_dump_json(indent=2),
    }
    current_feedback = feedback
    last_error: Exception | None = None

    for _ in range(max_retries + 1):
        feedback_block = f"\n\nValidation Feedback (FIX THIS):\n{current_feedback}" if current_feedback else ""
        result = invoke_structured(
            prompt,
            ScriptWriterOutput,
            {**base_inputs, "feedback_block": feedback_block},
            agent_name="script_writer",
            temperature=0.25,
        )
        try:
            validate_script_coverage(result, pedagogy)
            return result
        except ValueError as exc:
            last_error = exc
            current_feedback = str(exc)

    raise last_error or ValueError("Script writing failed validation.")


def compose_teaching_output(
    pedagogy: PedagogyPlanOutput,
    script: ScriptWriterOutput,
) -> TeachingOutput:
    """Compose PedagogyPlanOutput + ScriptWriterOutput into canonical TeachingOutput."""
    validate_script_coverage(script, pedagogy)
    script_by_stage = {item.stage: item for item in script.scripts}
    sections: list[TeachingSection] = []
    for p_sec in pedagogy.sections:
        s_sec = script_by_stage[p_sec.stage]
        sections.append(TeachingSection(
            stage=p_sec.stage,
            pedagogical_objective=p_sec.pedagogical_objective,
            prerequisites=p_sec.prerequisites,
            spoken_script=s_sec.spoken_script,
            key_invariant=p_sec.key_invariant,
            likely_misconception=p_sec.likely_misconception,
            misconception_correction=p_sec.misconception_correction,
            transition_from_previous=p_sec.transition_from_previous,
            prediction_prompt=p_sec.prediction_prompt,
            prediction_answer=p_sec.prediction_answer,
        ))
    return TeachingOutput(sections=sections, accuracy_check=pedagogy.accuracy_check)
