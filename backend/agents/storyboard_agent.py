from pydantic import BaseModel
from langchain_core.prompts import ChatPromptTemplate

from backend.agents.llm_factory import get_llm
from backend.services.load_prompt import load_prompt
from backend.schemas.storyboard_schema import StoryboardOutput

def run_storyboard_agent(teaching_output: BaseModel, solver_output: BaseModel) -> StoryboardOutput:

    # Build LLM
    llm = get_llm(temperature=0.1).with_structured_output(StoryboardOutput)

    # Build Prompt
    prompt = ChatPromptTemplate.from_messages([
        ("system", load_prompt("storyboard_prompt.md")),
        ("human", "Content to teach:\n{teaching_output}\ncode, examples and complexities:\n{solver_output}"),
    ])

    chain = prompt | llm

    return chain.invoke({
        "solver_output": solver_output,
        "teaching_output": teaching_output,
    })