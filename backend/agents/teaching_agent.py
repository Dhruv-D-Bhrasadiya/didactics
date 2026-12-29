from pydantic import BaseModel
from langchain_core.prompts import ChatPromptTemplate

from backend.agents.llm_factory import invoke_structured
from backend.services.load_prompt import load_prompt
from backend.schemas.teaching_schema import TeachingOutput, TeachingStageName


def run_teaching_agent(problem: str, solver_output: BaseModel) -> TeachingOutput:
    prompt = ChatPromptTemplate.from_messages([
        ("system", load_prompt("teaching_prompt.md")),
        ("human", "Fetched LeetCode Problem:\n{problem}\nVerified Solution:\n{solver_output}"),
    ])
    result = invoke_structured(prompt, TeachingOutput,
        {"solver_output": solver_output.model_dump_json(indent=2), "problem": problem},
        agent_name="teaching", temperature=0.1)

    has_intermediate = any(item.approach_tier == "Intermediate Optimization" for item in solver_output.approaches)
    expected = [stage for stage in TeachingStageName
                if has_intermediate or stage != TeachingStageName.INTERMEDIATE_APPROACH]
    actual = [section.stage for section in result.sections]
    if actual != expected:
        raise ValueError("Teaching coverage check failed: include every canonical stage and omit the intermediate stage only when no intermediate solver approach exists.")
    if result.accuracy_check.unsupported_claims:
        raise ValueError("Teaching accuracy check found unsupported claims.")
    if not result.accuracy_check.verified_facts:
        raise ValueError("Teaching accuracy check must include source-verified facts.")
    return result
