import ast
import os
import re
import subprocess
import sys
from pathlib import Path

from backend.configs import MANIM_RENDER_TIMEOUT_SECONDS

REPO_ROOT = Path(__file__).resolve().parents[2]


def check_syntax(script_path: Path) -> tuple[bool, str]:
    try:
        ast.parse(Path(script_path).read_text(encoding="utf-8"), filename=str(script_path))
        return True, ""
    except (SyntaxError, OSError) as exc:
        return False, str(exc)


def check_scene_syntax(method_source: str, expected_name: str) -> tuple[bool, str]:
    """Validate syntax of one isolated scene method without touching other scenes."""
    try:
        tree = ast.parse(method_source)
    except SyntaxError as exc:
        return False, f"{expected_name} syntax error: {exc}"
    funcs = [n for n in tree.body if isinstance(n, ast.FunctionDef)]
    if len(funcs) != 1 or funcs[0].name != expected_name:
        return False, f"Expected exactly one function named {expected_name}."
    return True, ""


def extract_failing_scene(render_log: str, source: str = "") -> int | None:
    """Pinpoint the exact 1-based scene index from a Manim traceback or log."""
    text = render_log or ""
    # Direct match on method names like `in scene_03` or `Scene03`
    for pattern in (r"\bin\s+scene_(\d+)\b", r"\bscene_(\d+)\b", r"\bScene(\d+)\b"):
        matches = re.findall(pattern, text)
        if matches:
            return int(matches[-1])

    # Fallback: map traceback line number against AST ranges of scene_XX in assembled source
    if source:
        line_matches = re.findall(r'File\s+"[^"]*solution_video\.py",\s+line\s+(\d+)', text)
        if line_matches:
            err_line = int(line_matches[-1])
            try:
                tree = ast.parse(source)
                for node in ast.walk(tree):
                    if isinstance(node, ast.FunctionDef) and node.name.startswith("scene_"):
                        start = getattr(node, "lineno", 0)
                        end = getattr(node, "end_lineno", start)
                        if start <= err_line <= end:
                            return int(node.name.split("_", 1)[1])
            except (SyntaxError, ValueError):
                pass
    return None


def _manim_env() -> dict[str, str]:
    env = os.environ.copy()
    existing_pythonpath = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = str(REPO_ROOT) + (os.pathsep + existing_pythonpath if existing_pythonpath else "")
    return env


def render_manim_video(
    script_path: Path,
    media_dir: Path,
    quality: str = "ql",
    scene_class: str = "LeetCodeExplanation",
    timeout: float | None = None,
) -> tuple[bool, str]:
    script_path = Path(script_path).resolve()
    media_dir = Path(media_dir).resolve()
    media_dir.mkdir(parents=True, exist_ok=True)
    quality_flag = quality if quality.startswith("q") else "q" + quality
    command = [
        sys.executable, "-m", "manim", f"-{quality_flag}",
        "--media_dir", str(media_dir),
        str(script_path), scene_class,
    ]
    effective_timeout = timeout if timeout is not None else MANIM_RENDER_TIMEOUT_SECONDS
    try:
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            cwd=str(REPO_ROOT),
            env=_manim_env(),
            timeout=effective_timeout,
        )
        output = (result.stdout or "") + ("\n" + result.stderr if result.stderr else "")
        return result.returncode == 0, output
    except subprocess.TimeoutExpired as exc:
        out = exc.stdout.decode() if isinstance(exc.stdout, bytes) else (exc.stdout or "")
        err = exc.stderr.decode() if isinstance(exc.stderr, bytes) else (exc.stderr or "")
        return False, f"Manim render timed out after {effective_timeout:.0f}s.\n{out}\n{err}"


def find_rendered_scene_clip(media_dir: Path, scene_class: str) -> Path | None:
    """Locate the newest rendered MP4 for a specific Manim scene class."""
    media_dir = Path(media_dir).resolve()
    if not media_dir.exists():
        return None
    candidates = [
        p for p in media_dir.rglob("*.mp4")
        if p.stem == scene_class and "partial_movie_files" not in str(p)
    ]
    if not candidates:
        return None
    return max(candidates, key=lambda p: p.stat().st_mtime)


def render_scene_video(
    wrapper_script: Path,
    scene_class: str,
    media_dir: Path,
    quality: str = "ql",
    timeout: float | None = None,
) -> tuple[bool, Path | None, str]:
    """Render one isolated scene class wrapper so failures never invalidate other scenes."""
    ok, log = render_manim_video(
        wrapper_script,
        media_dir,
        quality=quality,
        scene_class=scene_class,
        timeout=timeout,
    )
    clip = find_rendered_scene_clip(media_dir, scene_class) if ok else None
    if ok and clip is None:
        return False, None, log + f"\nRendered clip for {scene_class} was not found in {media_dir}."
    return ok, clip, log
