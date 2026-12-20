import subprocess
import sys
from pathlib import Path


def check_syntax(script_path: Path) -> tuple[bool, str]:
    res = subprocess.run(
        [sys.executable, "-m", "py_compile", str(script_path)],
        capture_output=True,
        text=True,
    )
    if res.returncode == 0:
        return True, ""
    return False, res.stderr or res.stdout


def render_manim_video(script_path: Path, media_dir: Path, quality: str = "ql") -> tuple[bool, str]:
    cmd = [
        "manim",
        f"-{quality if quality.startswith('q') else 'q' + quality}",
        "--media_dir",
        str(media_dir),
        str(script_path),
        "LeetCodeExplanation",
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode == 0:
        return True, res.stdout
    return False, res.stderr or res.stdout
