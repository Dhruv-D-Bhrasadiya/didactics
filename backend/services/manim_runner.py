import ast
import os
import subprocess
import sys
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[2]


def check_syntax(script_path: Path) -> tuple[bool, str]:
    try:
        ast.parse(Path(script_path).read_text(encoding="utf-8"), filename=str(script_path))
        return True, ""
    except (SyntaxError, OSError) as exc:
        return False, str(exc)


def render_manim_video(script_path: Path, media_dir: Path, quality: str = "ql") -> tuple[bool, str]:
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
    result = subprocess.run(command, capture_output=True, text=True, cwd=str(REPO_ROOT), env=env)
    output = (result.stdout or "") + ("\n" + result.stderr if result.stderr else "")
    return result.returncode == 0, output
