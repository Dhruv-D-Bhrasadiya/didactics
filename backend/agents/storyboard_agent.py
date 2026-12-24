from pydantic import BaseModel
from langchain_core.prompts import ChatPromptTemplate

from backend.agents.llm_factory import invoke_structured
from backend.services.load_prompt import load_prompt
from backend.schemas.storyboard_schema import StoryboardOutput


def run_storyboard_agent(teaching_output: BaseModel, solver_output: BaseModel) -> StoryboardOutput:
    prompt = ChatPromptTemplate.from_messages([
        ("system", load_prompt("storyboard_prompt.md")),
        ("human", "TeachingOutput:\n{teaching_output}\n\nSolverOutput:\n{solver_output}"),
    ])
    result = invoke_structured(prompt, StoryboardOutput,
        {"solver_output": solver_output.model_dump_json(indent=2),
         "teaching_output": teaching_output.model_dump_json(indent=2)},
        agent_name="storyboard", temperature=0.1)
    return result
