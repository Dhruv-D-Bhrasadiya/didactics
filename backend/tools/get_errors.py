import json
import re

from langchain_core.tools import tool

from backend.tools.workspace import WorkspaceManager


def build_get_errors_tool(workspace: WorkspaceManager):

    @tool
    def get_render_errors() -> str:
        """
        Extract errors and traceback information from the latest Manim render.
        Call this after a failed render to understand what went wrong.
        """

        try:
            log_path = workspace.get_log_path()
            metadata_path = workspace.get_run_metadata_path()

            if not log_path.exists():
                return "No render logs found. Run a Manim scene first."

            log_content = log_path.read_text(
                encoding="utf-8",
                errors="replace",
            )

            metadata = {}

            if metadata_path.exists():
                metadata = json.loads(
                    metadata_path.read_text(encoding="utf-8")
                )

            error_lines = []

            for line in log_content.splitlines():
                stripped = line.strip()

                if (
                    "error" in stripped.lower()
                    or "exception" in stripped.lower()
                    or stripped.startswith("Traceback")
                    or re.search(r"File \".+\", line \d+", stripped)
                ):
                    error_lines.append(stripped)

            status = "SUCCESS" if metadata.get("success") else "FAILED"

            if not error_lines:
                return (
                    f"Latest render status: {status}\n"
                    "No obvious error lines were detected in the log.\n"
                    "Read the complete log if more context is required."
                )

            return (
                f"Latest render status: {status}\n\n"
                + "\n".join(error_lines[-40:])
            )

        except Exception as exc:
            return f"Error extracting render errors: {str(exc)}"

    return get_render_errors