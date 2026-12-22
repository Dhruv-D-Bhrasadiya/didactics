import json

from langchain_core.prompts import ChatPromptTemplate

from backend.agents.llm_factory import get_llm
from backend.services.load_prompt import load_prompt
from backend.schemas.storyboard_schema import StoryboardOutput
from backend.schemas.animator_schema import ManimScriptOutput

def run_animator_agent(storyboard: StoryboardOutput, audio_manifest: list[dict], error_feedback: str = "", previous_code: str = "",) -> str:
    llm = get_llm(temperature=0.1).with_structured_output(ManimScriptOutput)

    human_msg = (
        "Storyboard JSON:\n{storyboard_json}\n\n"
        "Audio Manifest (Exact File Paths & Durations):\n{audio_json}"
    )
    if error_feedback:
        human_msg += (
            "\n\nPREVIOUS ATTEMPT FAILED WITH ERROR:\n{error_feedback}\n\n"
            "Previous Code:\n{previous_code}\n\n"
            "Fix the error and return complete, valid Manim Python code."
        )

    prompt = ChatPromptTemplate.from_messages([
        ("system", load_prompt("animator_prompt.md")),
        ("human", human_msg),
    ])
    chain = prompt | llm
    result: ManimScriptOutput = chain.invoke({
        "storyboard_json": storyboard.model_dump_json(indent=2),
        "audio_json": json.dumps(audio_manifest, indent=2),
        "error_feedback": error_feedback,
        "previous_code": previous_code,
    })
    return result.python_code