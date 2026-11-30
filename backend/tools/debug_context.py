import json
import re

from langchain_core.tools import tool

from backend.tools.workspace import WorkspaceManager


TRACEBACK_PATTERN = re.compile(
    r'File "(.+?)", line (\d+), in (.+)'
)


def build_debug_context_tool(workspace: WorkspaceManager):

    @tool
    def inspect_debug_context(context_lines: int = 5) -> str:
        """
        Inspect the latest Manim render failure.

        Returns render metadata, traceback details, and relevant source
        code around traceback line numbers. Use this before fixing a failed render.
        """

        try:
            log_path = workspace.get_log_path()
            metadata_path = workspace.get_run_metadata_path()

            if not log_path.exists():
                return "No render log found. Run a Manim scene first."

            if not 1 <= context_lines <= 15:
                return "context_lines must be between 1 and 15."

            log_content = log_path.read_text(
                encoding="utf-8",
                errors="replace",
            )

            metadata = {}

            if metadata_path.exists():
                metadata = json.loads(
                    metadata_path.read_text(encoding="utf-8")
                )

            output = [
                "========== RENDER DEBUG REPORT ==========",
                f"Scene: {metadata.get('scene_name', 'Unknown')}",
                f"Source: {metadata.get('file_path', 'Unknown')}",
                f"Success: {metadata.get('success', 'Unknown')}",
                f"Timed out: {metadata.get('timed_out', False)}",
                "",
                "========== TRACEBACK ==========",
            ]

            traceback_lines = [
                line for line in log_content.splitlines()
                if (
                    "Traceback" in line
                    or "Error" in line
                    or "Exception" in line
                    or TRACEBACK_PATTERN.search(line)
                )
            ]

            output.extend(traceback_lines[-40:] or ["No traceback detected."])

            output.extend([
                "",
                "========== SOURCE CONTEXT ==========",
            ])

            source_file = metadata.get("file_path")

            if source_file:
                try:
                    source_path = workspace.resolve_path(source_file)

                    if source_path.is_file():
                        source_lines = source_path.read_text(
                            encoding="utf-8",
                            errors="replace",
                        ).splitlines()

                        line_numbers = set()

                        for line in log_content.splitlines():
                            match = TRACEBACK_PATTERN.search(line)

                            if not match:
                                continue

                            # Only include frames that refer to this source file.
                            frame_path = match.group(1)

                            if (
                                frame_path.endswith(source_file)
                                or frame_path.endswith(str(source_path))
                            ):
                                line_numbers.add(int(match.group(2)))

                        if not line_numbers:
                            output.append(
                                "No matching source line numbers found."
                            )

                        for line_number in sorted(line_numbers):
                            start = max(1, line_number - context_lines)
                            end = min(
                                len(source_lines),
                                line_number + context_lines,
                            )

                            output.append(
                                f"\n--- Lines {start}-{end} "
                                f"(error at {line_number}) ---"
                            )

                            for index in range(start - 1, end):
                                marker = ">>" if index + 1 == line_number else "  "
                                output.append(
                                    f"{marker} {index + 1}: {source_lines[index]}"
                                )

                    else:
                        output.append("Source file no longer exists.")

                except Exception as exc:
                    output.append(
                        f"Could not inspect source file: {str(exc)}"
                    )
            else:
                output.append("No source file recorded in render metadata.")

            output.extend([
                "",
                "========== END DEBUG REPORT ==========",
            ])

            return "\n".join(output)

        except Exception as exc:
            return f"Error generating debug context: {str(exc)}"

    return inspect_debug_context