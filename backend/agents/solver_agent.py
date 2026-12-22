from langchain_core.prompts import ChatPromptTemplate
from backend.schemas.solver_schema import SolverOutput
from backend.agents.llm_factory import get_llm
from backend.services.load_prompt import load_prompt

def run_solver_agent(problem: str, language: str) -> SolverOutput:

    # Build LLM
    llm = get_llm(temperature=0.1).with_structured_output(SolverOutput)

    # Build Prompt
    prompt = ChatPromptTemplate.from_messages([
        ("system", load_prompt("solver_prompt.md")),
        ("human", "Fetched LeetCode Problem:\n{problem}"),
    ])

    chain = prompt | llm

    return chain.invoke({
        "language": language,
        "problem": problem,
    })