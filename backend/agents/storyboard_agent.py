from pydantic import BaseModel
from langchain_core.prompts import ChatPromptTemplate

from backend.agents.llm_factory import invoke_structured
from backend.services.load_prompt import load_prompt
from backend.schemas.storyboard_schema import StoryboardOutput


def _validate_storyboard_coverage(result: StoryboardOutput, teaching_output: BaseModel, solver_output: BaseModel):
    expected = {section.stage.value for section in teaching_output.sections}
    covered = {stage for scene in result.scenes for stage in scene.teaching_stages_covered}
    if covered != expected:
        missing = sorted(expected - covered)
        extra = sorted(covered - expected)
        raise ValueError(f"Storyboard stage coverage mismatch. Missing={missing}; unexpected={extra}.")

    source_lines = {line.strip() for approach in solver_output.approaches
                    for line in approach.code.splitlines() if line.strip()}
    budget = result.visual_complexity.estimated_element_budget
    for scene in result.scenes:
        ids = [element.element_id for element in scene.visual_elements]
        if len(ids) != len(set(ids)):
            raise ValueError(f"Scene {scene.scene_index} contains duplicate visual element IDs.")
        if len(ids) > budget:
            raise ValueError(f"Scene {scene.scene_index} exceeds the visual element budget.")
        if scene.code_lines and not all(line.strip() in source_lines for line in scene.code_lines):
            raise ValueError(f"Scene {scene.scene_index} contains code lines not found in SolverOutput.")
        known_ids = set(ids)
        for beat in scene.beats:
            if known_ids and not any(element_id in beat.visual_action for element_id in known_ids):
                raise ValueError(f"Scene {scene.scene_index}, beat {beat.beat_index} does not reference a storyboard element.")


def run_storyboard_agent(teaching_output: BaseModel, solver_output: BaseModel) -> StoryboardOutput:
    prompt = ChatPromptTemplate.from_messages([
        ("system", load_prompt("storyboard_prompt.md")),
        ("human", "TeachingOutput:\n{teaching_output}\n\nSolverOutput:\n{solver_output}"),
    ])
    result = invoke_structured(prompt, StoryboardOutput,
        {"solver_output": solver_output.model_dump_json(indent=2),
         "teaching_output": teaching_output.model_dump_json(indent=2)},
        agent_name="storyboard", temperature=0.1)
    _validate_storyboard_coverage(result, teaching_output, solver_output)
    return result
