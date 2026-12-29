import base64
import json
from pathlib import Path
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.prompts import ChatPromptTemplate

from backend.agents.llm_factory import invoke_structured, invoke_structured_messages
from backend.configs import MAX_REVIEW_FRAMES
from backend.schemas.review_schema import AnimationReviewOutput, ReviewEvidence, ReviewIssue
from backend.schemas.storyboard_schema import StoryboardOutput
from backend.services.llm_telemetry import log_agent_event
from backend.services.load_prompt import load_prompt
from backend.services.manim_runner import extract_failing_scene


def _compact_audio_manifest(audio_manifest: list[dict]) -> list[dict]:
    """Strip noisy stderr/hundreds of timestamps to cut review input tokens sharply."""
    compact = []
    for item in audio_manifest or []:
        words = item.get("word_timestamps") or []
        quality = item.get("audio_quality") or {}
        compact.append({
            "scene_index": item.get("scene_index"),
            "duration_seconds": item.get("duration_seconds"),
            "provider": item.get("provider"),
            "alignment_method": item.get("alignment_method"),
            "word_count": len(words),
            "first_word_start": words[0].get("start") if words else None,
            "last_word_end": words[-1].get("end") if words else None,
            "non_silent_check": quality.get("non_silent_check"),
        })
    return compact


def _deterministic_failure_review(
    manim_code: str,
    render_log: str,
    checks: dict,
) -> AnimationReviewOutput:
    """Zero-token deterministic review when syntax/render failed (no video produced)."""
    syntax_ok = checks.get("syntax_passed", True)
    failing_scene = extract_failing_scene(render_log, manim_code)
    tail = (render_log or "").strip()[-1500:]
    defect = "Python syntax check failed." if not syntax_ok else "Manim render failed."
    source_issues = (checks.get("source_check") or {}).get("issues") or []
    critical_list = [defect]
    if source_issues:
        critical_list.extend(source_issues[:5])

    return AnimationReviewOutput(
        algorithm_correctness=7,
        pedagogical_quality=7,
        animation_quality=1,
        audio_quality=8 if checks.get("audio_passed") else 3,
        sync_quality=1,
        issues=[
            ReviewIssue(
                severity="critical",
                category="code" if not syntax_ok else "render",
                scene_index=failing_scene,
                description=f"{defect} {tail[:400]}".strip(),
                fix_suggestion=(
                    f"Repair scene_{failing_scene:02d} syntax/runtime error shown in the traceback."
                    if failing_scene
                    else "Repair the traceback error in solution_video.py."
                ),
                evidence=[
                    ReviewEvidence(
                        artifact="render_log",
                        location=f"scene {failing_scene}" if failing_scene else "solution_video.py",
                        observed=tail[:500] or defect,
                    )
                ],
            )
        ],
        critical_failures=critical_list,
        rendered_frames_reviewed=0,
        approved=False,
    )


def _review_messages(storyboard, audio_manifest, manim_code, render_log, automated_checks, frame_samples):
    summary = (
        "Storyboard:\n" + storyboard.model_dump_json()
        + "\n\nAudio summary:\n" + json.dumps(_compact_audio_manifest(audio_manifest))
        + "\n\nManim source:\n" + manim_code
        + "\n\nRender log (tail):\n" + (render_log or "")[-2500:]
        + "\n\nAutomated checks:\n" + json.dumps(automated_checks or {})
        + "\n\nEach attached image below is labeled with scene_index, timestamp, and pixel checks."
    )
    content: list[dict] = [{"type": "text", "text": summary}]
    attached = []
    for sample in frame_samples[:MAX_REVIEW_FRAMES]:
        path = Path(sample.get("path", ""))
        if not path.exists():
            continue
        encoded = base64.b64encode(path.read_bytes()).decode("ascii")
        label = (
            f"FRAME scene_index={sample.get('scene_index')} "
            f"t={sample.get('timestamp_seconds')}s "
            f"pixel_checks={json.dumps(sample.get('pixel_checks', {}))}"
        )
        content.append({"type": "text", "text": label})
        content.append({"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{encoded}"}})
        attached.append(sample)
    return [SystemMessage(content=load_prompt("review_prompt.md")), HumanMessage(content=content)], attached


def extract_flagged_scenes(review: AnimationReviewOutput) -> list[int]:
    """Return sorted 1-based scene indexes requiring targeted regeneration."""
    return sorted({
        int(issue.scene_index)
        for issue in review.issues
        if issue.severity in {"critical", "major"} and issue.scene_index is not None
    })


def run_review_agent(
    storyboard: StoryboardOutput,
    audio_manifest: list[dict],
    manim_code: str,
    render_log: str,
    automated_checks: dict | None = None,
) -> AnimationReviewOutput:
    checks = automated_checks or {}

    # Save 100% of review LLM tokens when syntax/render deterministically failed!
    if checks and (not checks.get("syntax_passed", True) or not checks.get("render_passed", True)):
        if not checks.get("video_check", {}).get("video_metadata_passed", False):
            log_agent_event("review", "deterministic_failure_review", {"reason": "syntax_or_render_failed"})
            return _deterministic_failure_review(manim_code, render_log, checks)

    frame_samples = checks.get("video_check", {}).get("frame_samples", [])
    result, frames_attached = None, []
    if frame_samples:
        messages, frames_attached = _review_messages(
            storyboard, audio_manifest, manim_code, render_log, checks, frame_samples
        )
        if frames_attached:
            try:
                result = invoke_structured_messages(
                    messages,
                    AnimationReviewOutput,
                    agent_name="review_rendered_frames",
                    temperature=0.0,
                )
            except Exception as exc:
                msg = str(exc).lower()
                # Do NOT double-spend on a second full text review when keys hit quota/budget!
                if any(m in msg for m in ("budget", "exhausted", "429", "quota", "resource_exhausted")):
                    raise
                frames_attached = []
                log_agent_event("review", "frame_review_fallback", {"reason": str(exc)[:500]})

    if result is None:
        prompt = ChatPromptTemplate.from_messages([
            ("system", load_prompt("review_prompt.md")),
            (
                "human",
                "Storyboard:\n{storyboard_json}\n\nAudio summary:\n{audio_json}\n\n"
                "Manim source:\n{manim_code}\n\nRender log (tail):\n{render_log}\n\n"
                "Automated checks:\n{automated_checks}",
            ),
        ])
        result = invoke_structured(
            prompt,
            AnimationReviewOutput,
            {
                "storyboard_json": storyboard.model_dump_json(),
                "audio_json": json.dumps(_compact_audio_manifest(audio_manifest)),
                "manim_code": manim_code,
                "render_log": (render_log or "")[-2500:],
                "automated_checks": json.dumps(checks),
            },
            agent_name="review",
            temperature=0.0,
        )

    result.rendered_frames_reviewed = len(frames_attached)
    # Surface deterministic blank/edge-clip warnings directly if reviewer missed them.
    for warn in checks.get("pixel_warnings") or []:
        if "blank/all-black" in warn and warn not in result.critical_failures:
            result.critical_failures.append(warn)

    blockers = list(result.critical_failures)
    blockers.extend(
        f"{issue.severity}: {issue.description}" for issue in result.issues
        if issue.severity in {"critical", "major"}
    )
    required_pass = checks.get("required_checks_passed", False)
    scores_pass = min(
        result.algorithm_correctness,
        result.pedagogical_quality,
        result.animation_quality,
        result.audio_quality,
        result.sync_quality,
    ) >= 7
    if blockers or not required_pass or not scores_pass:
        result.approved = False
        if not required_pass and "Required deterministic quality checks did not all pass." not in result.critical_failures:
            result.critical_failures.append("Required deterministic quality checks did not all pass.")
    return result
