import base64
import json
from pathlib import Path
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.prompts import ChatPromptTemplate

from backend.agents.llm_factory import invoke_structured, invoke_structured_messages
from backend.schemas.review_schema import AnimationReviewOutput
from backend.schemas.storyboard_schema import StoryboardOutput
from backend.services.llm_telemetry import log_agent_event
from backend.services.load_prompt import load_prompt


def _select_frames_for_review(frame_samples: list[dict], max_frames: int = 12) -> list[dict]:
    """Select balanced per-scene frames up to max_frames (prioritizing mid/problematic frames)."""
    valid = [f for f in frame_samples if Path(f.get("path", "")).exists()]
    if len(valid) <= max_frames:
        return valid
    # Prioritize flagged frames first (blank / edge clip), then evenly stride the rest.
    flagged = [
        f for f in valid
        if f.get("pixel_checks", {}).get("blank") or f.get("pixel_checks", {}).get("edge_clip_warning")
    ]
    selected = flagged[:max_frames]
    selected_paths = {f["path"] for f in selected}
    remaining = [f for f in valid if f["path"] not in selected_paths]
    slots = max_frames - len(selected)
    if slots > 0 and remaining:
        step = len(remaining) / slots
        for i in range(slots):
            selected.append(remaining[min(len(remaining) - 1, int(i * step))])
    return sorted(
        selected,
        key=lambda item: (item.get("scene_index") or 0, float(item.get("timestamp_seconds") or 0.0)),
    )


def _review_messages(storyboard, audio_manifest, manim_code, render_log, automated_checks, frame_samples):
    summary = (
        "Storyboard:\n" + storyboard.model_dump_json(indent=2)
        + "\n\nAudio manifest and audio checks:\n" + json.dumps(audio_manifest, indent=2)
        + "\n\nManim source:\n" + manim_code
        + "\n\nRender log:\n" + render_log[-8000:]
        + "\n\nAutomated checks and rendered-media metadata:\n" + json.dumps(automated_checks or {}, indent=2)
        + "\n\nEach attached image below is labeled with its exact scene_index, timestamp, and pixel checks."
    )
    content: list[dict] = [{"type": "text", "text": summary}]
    attached = []
    for sample in _select_frames_for_review(frame_samples, max_frames=12):
        path = Path(sample.get("path", ""))
        if not path.exists():
            continue
        encoded = base64.b64encode(path.read_bytes()).decode("ascii")
        label = (
            f"FRAME — scene_index={sample.get('scene_index')}, "
            f"timestamp={sample.get('timestamp_seconds')}s, "
            f"pixel_checks={json.dumps(sample.get('pixel_checks', {}))}"
        )
        content.append({"type": "text", "text": label})
        content.append({"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{encoded}"}})
        attached.append(sample)
    return [SystemMessage(content=load_prompt("review_prompt.md")), HumanMessage(content=content)], attached


def extract_repair_routes(review: AnimationReviewOutput) -> dict[str, set[int]]:
    """Aggregate actionable repair ticket targets per stage."""
    routes: dict[str, set[int]] = {
        "animator": set(),
        "audio": set(),
        "storyboard": set(),
        "script_writer": set(),
        "solver": set(),
    }
    for ticket in review.repair_tickets:
        if ticket.severity not in {"critical", "major"}:
            continue
        target = ticket.route_to
        if target in routes and ticket.scene_index is not None:
            routes[target].add(int(ticket.scene_index))
        elif target in routes:
            routes[target]  # marker exists even if global

    # Also inspect issues if the model emitted issues without matching repair_tickets.
    if not any(routes.values()):
        for issue in review.issues:
            if issue.severity not in {"critical", "major"} or issue.scene_index is None:
                continue
            if issue.category == "audio":
                routes["audio"].add(int(issue.scene_index))
            elif issue.category == "algorithm_correctness":
                routes["solver"].add(int(issue.scene_index))
            elif issue.category == "pedagogy":
                routes["storyboard"].add(int(issue.scene_index))
            else:
                routes["animator"].add(int(issue.scene_index))
    return routes


def run_review_agent(
    storyboard: StoryboardOutput,
    audio_manifest: list[dict],
    manim_code: str,
    render_log: str,
    automated_checks: dict | None = None,
) -> AnimationReviewOutput:
    checks = automated_checks or {}
    frame_samples = checks.get("video_check", {}).get("frame_samples", [])
    result, frames_attached = None, []
    if frame_samples:
        try:
            messages, frames_attached = _review_messages(
                storyboard, audio_manifest, manim_code, render_log, checks, frame_samples
            )
            result = invoke_structured_messages(
                messages,
                AnimationReviewOutput,
                agent_name="review_rendered_frames",
                temperature=0.0,
            )
        except Exception as exc:
            frames_attached = []
            log_agent_event("review", "frame_review_fallback", {"reason": str(exc)[:500]})

    if result is None:
        prompt = ChatPromptTemplate.from_messages([
            ("system", load_prompt("review_prompt.md")),
            (
                "human",
                "Storyboard:\n{storyboard_json}\n\nAudio manifest and audio checks:\n{audio_json}\n\n"
                "Manim source:\n{manim_code}\n\nRender log:\n{render_log}\n\n"
                "Automated checks and rendered-media metadata:\n{automated_checks}",
            ),
        ])
        result = invoke_structured(
            prompt,
            AnimationReviewOutput,
            {
                "storyboard_json": storyboard.model_dump_json(indent=2),
                "audio_json": json.dumps(audio_manifest, indent=2),
                "manim_code": manim_code,
                "render_log": render_log[-8000:],
                "automated_checks": json.dumps(checks, indent=2),
            },
            agent_name="review",
            temperature=0.0,
        )

    result.rendered_frames_reviewed = len(frames_attached)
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
