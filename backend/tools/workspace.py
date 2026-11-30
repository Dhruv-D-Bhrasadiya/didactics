from pathlib import Path
from typing import Optional


class WorkspaceManager:
    """
    Manages a secure, isolated workspace for one animation run.
    All file operations are restricted to this workspace.
    """

    def __init__(self, run_id: str, output_root: str = "out/runs"):
        self.run_id = run_id

        self.run_dir = Path(output_root).resolve() / run_id
        self.workspace_dir = self.run_dir / "animation_workspace"
        self.media_dir = self.workspace_dir / "media"
        self.logs_dir = self.run_dir / "logs"

        self.create_workspace()

    def create_workspace(self):
        """Create the workspace directory structure."""

        self.workspace_dir.mkdir(parents=True, exist_ok=True)
        self.media_dir.mkdir(parents=True, exist_ok=True)
        self.logs_dir.mkdir(parents=True, exist_ok=True)

    def resolve_path(self, relative_path: str) -> Path:
        """
        Resolve a relative path and ensure it remains inside the workspace.
        Reject absolute paths and path traversal.
        """

        path = Path(relative_path)

        if path.is_absolute():
            raise ValueError("Absolute paths are not allowed.")

        if not relative_path.strip():
            raise ValueError("File path cannot be empty.")

        resolved = (self.workspace_dir / path).resolve()

        try:
            resolved.relative_to(self.workspace_dir.resolve())
        except ValueError:
            raise ValueError("Access outside the animation workspace is forbidden.")

        return resolved

    def get_log_path(self) -> Path:
        return self.logs_dir / "latest_render.log"

    def get_run_metadata_path(self) -> Path:
        return self.logs_dir / "latest_run.json"

    def get_media_dir(self) -> Path:
        return self.media_dir