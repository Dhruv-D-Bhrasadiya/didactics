from langchain_core.prompts import ChatPromptTemplate
from backend.schemas.solver_schema import SolverOutput
from backend.agents.llm_factory import invoke_structured
from backend.services.load_prompt import load_prompt


def run_solver_agent(problem: str, language: str) -> SolverOutput:
    prompt = ChatPromptTemplate.from_messages([
        ("system", load_prompt("solver_prompt.md")),
        ("human", "Programming language: {language}\nFetched LeetCode Problem:\n{problem}"),
    ])
    return invoke_structured(prompt, SolverOutput, {"language": language, "problem": problem},
                             agent_name="solver", temperature=0.1)
