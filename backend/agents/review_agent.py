import json
from langchain_core.prompts import ChatPromptTemplate

from backend.schemas.review_schema import AnimationReviewOutput
from backend.schemas.storyboard_schema import StoryboardOutput
from backend.agents.llm_factory import get_llm
from backend.services.load_prompt import load_prompt

def run_review_agent(storyboard: StoryboardOutput, audio_manifest: list[dict], manim_code: str, render_log: str,) -> AnimationReviewOutput:
    llm = get_llm(temperature=0.0).with_structured_output(AnimationReviewOutput)
    prompt = ChatPromptTemplate.from_messages([
        ("system", load_prompt("content/prompts/review_prompt.md")),
        ("human", (
            "Storyboard:\n{storyboard_json}\n\n"
            "Audio manifest:\n{audio_json}\n\n"
            "Manim source:\n{manim_code}\n\n"
            "Render log:\n{render_log}"
        )),
    ])
    chain = prompt | llm
    result = chain.invoke({
        "storyboard_json": storyboard.model_dump_json(indent=2),
        "audio_json": json.dumps(audio_manifest, indent=2),
        "manim_code": manim_code,
        "render_log": render_log[-6000:],
    })

    print(result.model_dump_json(indent=2))

    return result