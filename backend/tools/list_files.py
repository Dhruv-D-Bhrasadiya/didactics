from langchain_core.tools import tool

from backend.tools.workspace import WorkspaceManager


def build_list_files_tool(workspace: WorkspaceManager):

    @tool
    def list_animation_files() -> str:
        """
        List all files available inside the animation workspace.
        Useful for understanding the current project structure.
        """

        try:
            files = []

            for path in workspace.workspace_dir.rglob("*"):
                if not path.is_file():
                    continue

                # Do not follow or expose files outside the workspace.
                resolved = path.resolve()

                try:
                    resolved.relative_to(workspace.workspace_dir.resolve())
                except ValueError:
                    continue

                relative_path = path.relative_to(workspace.workspace_dir)
                files.append(str(relative_path).replace("\\", "/"))

            if not files:
                return "The animation workspace is empty."

            return "\n".join(sorted(files))

        except Exception as exc:
            return f"Error listing files: {str(exc)}"

    return list_animation_files