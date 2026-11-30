from backend.tools.workspace import WorkspaceManager

from backend.tools.write_file import build_write_file_tool
from backend.tools.update_file import build_update_file_tool
from backend.tools.read_file import build_read_file_tool
from backend.tools.list_files import build_list_files_tool
from backend.tools.run_manim import build_run_manim_tool
from backend.tools.get_errors import build_get_errors_tool
from backend.tools.debug_context import build_debug_context_tool


def build_tools(
    run_id: str,
    output_root: str = "out/runs",
):
    """
    Build all Animation Engineer tools for a specific run.

    Each run gets its own workspace, logs, and media directory.
    """

    workspace = WorkspaceManager(
        run_id=run_id,
        output_root=output_root,
    )

    tools = [
        build_write_file_tool(workspace),
        build_update_file_tool(workspace),
        build_read_file_tool(workspace),
        build_list_files_tool(workspace),
        build_run_manim_tool(workspace),
        build_get_errors_tool(workspace),
        build_debug_context_tool(workspace),
    ]

    return tools