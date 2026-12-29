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


def extract_failing_scene(render_log: str, source: str = "") -> int | None:
    """Pinpoint exact 1-based scene index from a Manim traceback or syntax diagnostic."""
    text = render_log or ""
    for pattern in (r"\bin\s+scene_(\d+)\b", r"\bscene_(\d+)\b"):
        matches = re.findall(pattern, text)
        if matches:
            return int(matches[-1])

    if source:
        line_matches = re.findall(r'line\s+(\d+)', text)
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


def render_manim_video(
    script_path: Path,
    media_dir: Path,
    quality: str = "ql",
    timeout: float | None = None,
) -> tuple[bool, str]:
    script_path = Path(script_path).resolve()
    media_dir = Path(media_dir).resolve()
    media_dir.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    existing_pythonpath = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = str(REPO_ROOT) + (os.pathsep + existing_pythonpath if existing_pythonpath else "")
    quality_flag = quality if quality.startswith("q") else "q" + quality
    command = [
        sys.executable, "-m", "manim", f"-{quality_flag}",
        "--media_dir", str(media_dir),
        str(script_path), "LeetCodeExplanation",
    ]
    effective_timeout = timeout if timeout is not None else MANIM_RENDER_TIMEOUT_SECONDS
    try:
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            cwd=str(REPO_ROOT),
            env=env,
            timeout=effective_timeout,
        )
        output = (result.stdout or "") + ("\n" + result.stderr if result.stderr else "")
        return result.returncode == 0, output
    except subprocess.TimeoutExpired as exc:
        out = exc.stdout.decode() if isinstance(exc.stdout, bytes) else (exc.stdout or "")
        err = exc.stderr.decode() if isinstance(exc.stderr, bytes) else (exc.stderr or "")
        return False, f"Manim render timed out after {effective_timeout:.0f}s.\n{out}\n{err}"
