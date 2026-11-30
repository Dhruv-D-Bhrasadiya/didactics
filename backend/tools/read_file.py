from langchain_core.tools import tool

from backend.tools.workspace import WorkspaceManager


def build_read_file_tool(workspace: WorkspaceManager):

    @tool
    def read_animation_file(file_path: str) -> str:
        """
        Read the contents of a file in the animation workspace.
        Use this to inspect existing source code before modifying it.
        """

        try:
            path = workspace.resolve_path(file_path)

            if not path.is_file():
                return f"Error: File not found: {file_path}"

            if path.suffix.lower() not in {".py", ".txt", ".json", ".md"}:
                return "Error: Unsupported file extension."

            content = path.read_text(encoding="utf-8")

            if len(content) > 50_000:
                content = content[:50_000] + "\n\n[Output truncated]"

            return content

        except Exception as exc:
            return f"Error reading file: {str(exc)}"

    return read_animation_file