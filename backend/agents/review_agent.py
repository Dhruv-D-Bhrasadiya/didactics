import json
from langchain_core.prompts import ChatPromptTemplate

from backend.schemas.review_schema import AnimationReviewOutput
from backend.schemas.storyboard_schema import StoryboardOutput
from backend.agents.llm_factory import invoke_structured
from backend.services.load_prompt import load_prompt


def run_review_agent(storyboard: StoryboardOutput, audio_manifest: list[dict],
                     manim_code: str, render_log: str,
                     automated_checks: dict | None = None) -> AnimationReviewOutput:
    prompt = ChatPromptTemplate.from_messages([
        ("system", load_prompt("review_prompt.md")),
        ("human", "Storyboard:\n{storyboard_json}\n\nAudio manifest and audio checks:\n{audio_json}\n\nManim source:\n{manim_code}\n\nRender log:\n{render_log}\n\nAutomated checks and rendered-media metadata:\n{automated_checks}"),
    ])
    result = invoke_structured(prompt, AnimationReviewOutput, {
        "storyboard_json": storyboard.model_dump_json(indent=2),
        "audio_json": json.dumps(audio_manifest, indent=2),
        "manim_code": manim_code,
        "render_log": render_log[-8000:],
        "automated_checks": json.dumps(automated_checks or {}, indent=2),
    }, agent_name="review", temperature=0.0)

    blockers = list(result.critical_failures)
    blockers.extend(f"{issue.severity}: {issue.description}" for issue in result.issues
                    if issue.severity in {"critical", "major"})
    checks = automated_checks or {}
    required_pass = checks.get("required_checks_passed", False)
    scores_pass = min(result.algorithm_correctness, result.pedagogical_quality,
                      result.animation_quality, result.audio_quality, result.sync_quality) >= 7
    if blockers or not required_pass or not scores_pass:
        result.approved = False
        if not required_pass and "Required deterministic quality checks did not all pass." not in result.critical_failures:
            result.critical_failures.append("Required deterministic quality checks did not all pass.")
    return result
