from pydantic import BaseModel
from langchain_core.prompts import ChatPromptTemplate

from backend.agents.llm_factory import get_llm
from backend.services.load_prompt import load_prompt
from backend.schemas.teaching_schema import TeachingOutput


def run_teaching_agent(problem: str, solver_output: BaseModel) -> TeachingOutput:

    # Build LLM
    llm = get_llm(temperature=0.1).with_structured_output(TeachingOutput)

    # Build Prompt
    prompt = ChatPromptTemplate.from_messages([
        ("system", load_prompt("teaching_prompt.md")),
        ("human", "Fetched LeetCode Problem:\n{problem}\nVerified Solution:\n{solver_output}"),
    ])

    chain = prompt | llm

    return chain.invoke({
        "solver_output": solver_output,
        "problem": problem,
    })