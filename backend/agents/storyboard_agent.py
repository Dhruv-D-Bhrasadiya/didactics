import json
from pydantic import BaseModel
from langchain_core.prompts import ChatPromptTemplate

from backend.agents.llm_factory import invoke_structured
from backend.schemas.storyboard_schema import ScenePlan, StoryboardOutput
from backend.services.load_prompt import load_prompt
from backend.services.manim_catalog import format_catalog_for_prompt


def _validate_scene(scene: ScenePlan, source_lines: set[str], budget: int) -> None:
    ids = [element.element_id for element in scene.visual_elements]
    if len(ids) != len(set(ids)):
        raise ValueError(f"Scene {scene.scene_index} contains duplicate visual element IDs.")
    if len(ids) > budget:
        raise ValueError(f"Scene {scene.scene_index} exceeds the visual element budget ({len(ids)} > {budget}).")
    if scene.code_lines and not all(line.strip() in source_lines for line in scene.code_lines):
        raise ValueError(f"Scene {scene.scene_index} contains code lines not found in SolverOutput.")
    known_ids = set(ids)
    for beat in scene.beats:
        if known_ids and not any(element_id in beat.visual_action for element_id in known_ids):
            raise ValueError(
                f"Scene {scene.scene_index}, beat {beat.beat_index} does not reference a storyboard element_id."
            )


def _validate_storyboard_coverage(result: StoryboardOutput, teaching_output: BaseModel, solver_output: BaseModel):
    expected = {section.stage.value for section in teaching_output.sections}
    covered = {stage for scene in result.scenes for stage in scene.teaching_stages_covered}
    if covered != expected:
        missing = sorted(expected - covered)
        extra = sorted(covered - expected)
        raise ValueError(f"Storyboard stage coverage mismatch. Missing={missing}; unexpected={extra}.")

    source_lines = {
        line.strip() for approach in solver_output.approaches
        for line in approach.code.splitlines() if line.strip()
    }
    budget = result.visual_complexity.estimated_element_budget
    for scene in result.scenes:
        _validate_scene(scene, source_lines, budget)


def _repair_single_scene(
    scene: ScenePlan,
    error_message: str,
    teaching_output: BaseModel,
    solver_output: BaseModel,
    budget: int,
) -> ScenePlan:
    """Repair only one invalid ScenePlan instead of regenerating the entire storyboard."""
    prompt = ChatPromptTemplate.from_messages([
        (
            "system",
            "You are Didactics' Visual Director performing a targeted single-scene repair. "
            "Fix the exact validation defect below while preserving scene_index, teaching_stages_covered, "
            "and algorithm accuracy.\n\n" + format_catalog_for_prompt(),
        ),
        (
            "human",
            "Validation Error:\n{error}\n\n"
            "Element budget limit: {budget}\n\n"
            "Broken ScenePlan:\n{scene}\n\n"
            "SolverOutput (exact code lines source of truth):\n{solver}\n\n"
            "Return ONLY the repaired ScenePlan.",
        ),
    ])
    return invoke_structured(
        prompt,
        ScenePlan,
        {
            "error": error_message,
            "budget": budget,
            "scene": scene.model_dump_json(indent=2),
            "solver": solver_output.model_dump_json(indent=2),
        },
        agent_name=f"storyboard_repair_scene_{scene.scene_index:02d}",
        temperature=0.1,
    )


def run_storyboard_agent(
    teaching_output: BaseModel,
    solver_output: BaseModel,
    tracer_report: BaseModel | None = None,
    feedback: str = "",
    max_retries: int = 3,
) -> StoryboardOutput:
    """Run Visual Director with deterministic trace grounding and per-scene targeted validation repair."""
    system_prompt = load_prompt("storyboard_prompt.md").replace(
        "{component_catalog}", format_catalog_for_prompt()
    )
    prompt = ChatPromptTemplate.from_messages([
        ("system", system_prompt),
        (
            "human",
            "TeachingOutput:\n{teaching_output}\n\n"
            "SolverOutput:\n{solver_output}\n\n"
            "Representative Deterministic Trace Steps:\n{trace_steps}{validation_feedback}",
        ),
    ])
    trace_steps = []
    if tracer_report is not None and hasattr(tracer_report, "sample_trace_summary"):
        trace_steps = tracer_report.sample_trace_summary(max_steps=25)

    source_lines = {
        line.strip() for approach in solver_output.approaches
        for line in approach.code.splitlines() if line.strip()
    }
    base_inputs = {
        "solver_output": solver_output.model_dump_json(indent=2),
        "teaching_output": teaching_output.model_dump_json(indent=2),
        "trace_steps": json.dumps(trace_steps, indent=2) if trace_steps else "None available.",
    }
    current_feedback = f"\n\nRepair Feedback:\n{feedback}" if feedback else ""
    last_error: Exception | None = None

    for _ in range(max_retries):
        result = invoke_structured(
            prompt,
            StoryboardOutput,
            {**base_inputs, "validation_feedback": current_feedback},
            agent_name="storyboard",
            temperature=0.1,
        )
        # First try surgical per-scene repair for any scene-level validation failure!
        budget = result.visual_complexity.estimated_element_budget
        repaired_scenes = list(result.scenes)
        for i, scene in enumerate(repaired_scenes):
            try:
                _validate_scene(scene, source_lines, budget)
            except ValueError as scene_err:
                try:
                    fixed = _repair_single_scene(
                        scene, str(scene_err), teaching_output, solver_output, budget
                    )
                    repaired_scenes[i] = fixed
                except Exception:
                    pass
        result = result.model_copy(update={"scenes": repaired_scenes})

        try:
            _validate_storyboard_coverage(result, teaching_output, solver_output)
            return result
        except ValueError as exc:
            last_error = exc
            current_feedback = (
                f"\n\nYour previous draft failed validation with:\n{exc}\n"
                "Fix this exact issue (ensure every beat.visual_action explicitly includes at least one "
                "element_id from that scene's visual_elements) and return the complete StoryboardOutput.\n"
                f"Previous draft:\n{result.model_dump_json(indent=2)}"
            )

    raise last_error or ValueError("Storyboard generation failed validation.")
