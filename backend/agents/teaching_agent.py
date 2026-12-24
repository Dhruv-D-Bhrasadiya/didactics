from pydantic import BaseModel
from langchain_core.prompts import ChatPromptTemplate

from backend.agents.llm_factory import invoke_structured
from backend.services.load_prompt import load_prompt
from backend.schemas.teaching_schema import TeachingOutput


def run_teaching_agent(problem: str, solver_output: BaseModel) -> TeachingOutput:
    prompt = ChatPromptTemplate.from_messages([
        ("system", load_prompt("teaching_prompt.md")),
        ("human", "Fetched LeetCode Problem:\n{problem}\nVerified Solution:\n{solver_output}"),
    ])
    result = invoke_structured(prompt, TeachingOutput,
        {"solver_output": solver_output.model_dump_json(indent=2), "problem": problem},
        agent_name="teaching", temperature=0.1)
    if result.accuracy_check.unsupported_claims:
        raise ValueError("Teaching accuracy check found unsupported claims.")
    return result
