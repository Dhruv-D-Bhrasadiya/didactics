from langchain_core.tools import tool

from backend.tools.workspace import WorkspaceManager


def build_update_file_tool(workspace: WorkspaceManager):

    @tool
    def update_animation_file(file_path: str, content: str) -> str:
        """
        Replace the contents of an existing file in the animation workspace.

        Use this to fix or modify existing Manim source code.
        This tool does not create new files.
        """

        try:
            path = workspace.resolve_path(file_path)

            if not path.is_file():
                return f"Error: File does not exist: {file_path}"

            if path.suffix.lower() not in {".py", ".txt", ".json", ".md"}:
                return "Error: Unsupported file extension."

            if len(content.encode("utf-8")) > 1_000_000:
                return "Error: File content exceeds the 1 MB limit."

            path.write_text(content, encoding="utf-8")

            return f"Successfully updated: {file_path}"

        except Exception as exc:
            return f"Error updating file: {str(exc)}"

    return update_animation_file