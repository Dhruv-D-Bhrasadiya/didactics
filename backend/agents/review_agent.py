import base64
import json
from pathlib import Path
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.prompts import ChatPromptTemplate

from backend.schemas.review_schema import AnimationReviewOutput
from backend.schemas.storyboard_schema import StoryboardOutput
from backend.agents.llm_factory import invoke_structured, invoke_structured_messages
from backend.services.load_prompt import load_prompt
from backend.services.llm_telemetry import log_agent_event


def _review_messages(storyboard, audio_manifest, manim_code, render_log, automated_checks, frame_samples):
    summary = (
        "Storyboard:\n" + storyboard.model_dump_json(indent=2) +
        "\n\nAudio manifest and audio checks:\n" + json.dumps(audio_manifest, indent=2) +
        "\n\nManim source:\n" + manim_code +
        "\n\nRender log:\n" + render_log[-8000:] +
        "\n\nAutomated checks and rendered-media metadata:\n" + json.dumps(automated_checks or {}, indent=2) +
        "\n\nThe attached images are sampled frames from the actual rendered video. Review only what these samples support."
    )
    content = [{"type": "text", "text": summary}]
    attached = []
    for sample in frame_samples[:5]:
        path = Path(sample.get("path", ""))
        if not path.exists():
            continue
        encoded = base64.b64encode(path.read_bytes()).decode("ascii")
        content.append({"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{encoded}"}})
        attached.append(sample)
    return [SystemMessage(content=load_prompt("review_prompt.md")),
            HumanMessage(content=content)], attached


def run_review_agent(storyboard: StoryboardOutput, audio_manifest: list[dict],
                     manim_code: str, render_log: str,
                     automated_checks: dict | None = None) -> AnimationReviewOutput:
    checks = automated_checks or {}
    frame_samples = checks.get("video_check", {}).get("frame_samples", [])
    result, frames_attached = None, []
    if frame_samples:
        try:
            messages, frames_attached = _review_messages(
                storyboard, audio_manifest, manim_code, render_log, checks, frame_samples)
            result = invoke_structured_messages(messages, AnimationReviewOutput,
                agent_name="review_rendered_frames", temperature=0.0)
        except Exception as exc:
            frames_attached = []
            log_agent_event("review", "frame_review_fallback", {"reason": str(exc)[:500]})

    if result is None:
        prompt = ChatPromptTemplate.from_messages([
            ("system", load_prompt("review_prompt.md")),
            ("human", "Storyboard:\n{storyboard_json}\n\nAudio manifest and audio checks:\n{audio_json}\n\nManim source:\n{manim_code}\n\nRender log:\n{render_log}\n\nAutomated checks and rendered-media metadata:\n{automated_checks}"),
        ])
        result = invoke_structured(prompt, AnimationReviewOutput, {
            "storyboard_json": storyboard.model_dump_json(indent=2),
            "audio_json": json.dumps(audio_manifest, indent=2),
            "manim_code": manim_code,
            "render_log": render_log[-8000:],
            "automated_checks": json.dumps(checks, indent=2),
        }, agent_name="review", temperature=0.0)

    result.rendered_frames_reviewed = len(frames_attached)
    blockers = list(result.critical_failures)
    blockers.extend(f"{issue.severity}: {issue.description}" for issue in result.issues
                    if issue.severity in {"critical", "major"})
    required_pass = checks.get("required_checks_passed", False)
    scores_pass = min(result.algorithm_correctness, result.pedagogical_quality,
                      result.animation_quality, result.audio_quality, result.sync_quality) >= 7
    if blockers or not required_pass or not scores_pass:
        result.approved = False
        if not required_pass and "Required deterministic quality checks did not all pass." not in result.critical_failures:
            result.critical_failures.append("Required deterministic quality checks did not all pass.")
    return result
