from langchain_core.tools import tool

from backend.tools.workspace import WorkspaceManager


def build_write_file_tool(workspace: WorkspaceManager):

    @tool
    def write_animation_file(file_path: str, content: str) -> str:
        """
        Create a new file in the animation workspace.

        Use this to create Manim Python files or supporting text files.
        This tool does not overwrite existing files.
        """

        try:
            path = workspace.resolve_path(file_path)

            allowed_extensions = {".py", ".txt", ".json", ".md"}

            if path.suffix.lower() not in allowed_extensions:
                return "Error: Unsupported file extension."

            if len(content.encode("utf-8")) > 1_000_000:
                return "Error: File content exceeds the 1 MB limit."

            path.parent.mkdir(parents=True, exist_ok=True)

            # Exclusive creation: fails if the file already exists.
            with path.open("x", encoding="utf-8") as file:
                file.write(content)

            return f"Successfully created: {file_path}"

        except FileExistsError:
            return (
                f"Error: {file_path} already exists. "
                "Use update_animation_file to modify it."
            )

        except Exception as exc:
            return f"Error creating file: {str(exc)}"

    return write_animation_file