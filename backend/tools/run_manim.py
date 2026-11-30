import json
import subprocess
import sys
from datetime import datetime, timezone

from langchain_core.tools import tool

from backend.tools.workspace import WorkspaceManager


def build_run_manim_tool(workspace: WorkspaceManager):

    @tool
    def run_manim_scene(
        file_path: str,
        scene_name: str,
        timeout_seconds: int = 180,
    ) -> str:
        """
        Run a Manim scene locally.

        Provide the relative Python file path and the exact Scene class name.
        The render runs in low-quality preview mode.
        Use get_render_errors or inspect_debug_context if rendering fails.
        """

        started_at = datetime.now(timezone.utc)

        try:
            source_path = workspace.resolve_path(file_path)

            if not source_path.is_file():
                return f"Error: Source file not found: {file_path}"

            if source_path.suffix.lower() != ".py":
                return "Error: Manim source file must have a .py extension."

            if not scene_name.isidentifier():
                return "Error: Invalid Python scene class name."

            if not 1 <= timeout_seconds <= 600:
                return "Error: timeout_seconds must be between 1 and 600."

            media_dir = workspace.get_media_dir()
            media_dir.mkdir(parents=True, exist_ok=True)

            command = [
                sys.executable,
                "-m",
                "manim",
                "-ql",
                "--media_dir",
                str(media_dir),
                str(source_path),
                scene_name,
            ]

            try:
                result = subprocess.run(
                    command,
                    cwd=str(workspace.workspace_dir),
                    capture_output=True,
                    text=True,
                    timeout=timeout_seconds,
                    check=False,
                )

                stdout = result.stdout or ""
                stderr = result.stderr or ""
                return_code = result.returncode
                timed_out = False

            except subprocess.TimeoutExpired as exc:
                stdout = exc.stdout or ""
                stderr = exc.stderr or ""

                if isinstance(stdout, bytes):
                    stdout = stdout.decode("utf-8", errors="replace")

                if isinstance(stderr, bytes):
                    stderr = stderr.decode("utf-8", errors="replace")

                return_code = -1
                timed_out = True

            combined_output = (
                f"COMMAND: {' '.join(command)}\n\n"
                f"STDOUT:\n{stdout}\n\n"
                f"STDERR:\n{stderr}"
            )

            workspace.get_log_path().write_text(
                combined_output,
                encoding="utf-8",
            )

            completed_at = datetime.now(timezone.utc)

            metadata = {
                "file_path": file_path,
                "scene_name": scene_name,
                "started_at": started_at.isoformat(),
                "completed_at": completed_at.isoformat(),
                "return_code": return_code,
                "success": return_code == 0 and not timed_out,
                "timed_out": timed_out,
                "timeout_seconds": timeout_seconds,
                "log_path": str(workspace.get_log_path()),
                "media_dir": str(media_dir),
            }

            workspace.get_run_metadata_path().write_text(
                json.dumps(metadata, indent=4),
                encoding="utf-8",
            )

            if timed_out:
                return (
                    f"Manim render timed out after {timeout_seconds} seconds.\n"
                    "Use inspect_debug_context to inspect the failure."
                )

            if return_code != 0:
                return (
                    f"Manim render failed with exit code {return_code}.\n"
                    "Use get_render_errors to inspect the error."
                )

            return (
                f"Manim render completed successfully.\n"
                f"Scene: {scene_name}\n"
                f"Source: {file_path}\n"
                f"Media directory: {media_dir}"
            )

        except FileNotFoundError:
            return (
                "Error: Manim could not be started. "
                "Check that Manim is installed in the backend's Python environment."
            )

        except Exception as exc:
            return f"Error running Manim: {str(exc)}"

    return run_manim_scene